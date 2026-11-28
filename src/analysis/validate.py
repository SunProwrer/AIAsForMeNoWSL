"""Проверка вопросов: качество, нейтральность, варианты ответа."""

from __future__ import annotations

import difflib
import logging
import re

from .llm import ChatClient
from .models import Question
from .prompts import build_judge_prompt
from .utils import normalize_text, normalize_whitespace

logger = logging.getLogger(__name__)

_LEADING_PATTERNS = [
    r"\bразве\b",
    r"\bнеужели\b",
    r"\bправда ли\b",
    r"\bсогласны ли вы,? что\b",
    r"\bне так ли\b",
    r"\bведь\b",
    r"\bочевидно,? что\b",
]

_ABSOLUTES = [
    r"\bвсегда\b",
    r"\bникогда\b",
    r"\bвсе люди\b",
    r"\bкаждый\b",
    r"\bникто\b",
    r"\bабсолютно все\b",
]

_LOADED = [
    r"\bужасн\w*\b",
    r"\bотличн\w*\b",
    r"\bплох\w*\b",
    r"\bлучш\w*\b",
    r"\bхудш\w*\b",
    r"\bочевидн\w*\b",
    r"\bконечно\b",
    r"\bбезусловно\b",
]

_BANNED_OPTIONS = [
    "все перечисленное",
    "все вышеперечисленное",
    "ничего из перечисленного",
    "ни один из вариантов",
]

_HARD_JUDGE_ISSUE = re.compile(
    r"дублир|повтор|составн|двойн|несколько вопросов|double|наводящ|оценочн",
    re.IGNORECASE,
)


def _matches_any(patterns: list[str], text: str) -> list[str]:
    lowered = text.lower()
    return [
        pattern
        for pattern in patterns
        if re.search(pattern, lowered, flags=re.IGNORECASE)
    ]


def neutrality_score(text: str) -> tuple[float, list[str]]:
    """Оценить нейтральность формулировки от 0 до 1."""
    score = 1.0
    issues: list[str] = []

    if _matches_any(_LEADING_PATTERNS, text):
        score -= 0.45
        issues.append("наводящая формулировка")

    absolutes = _matches_any(_ABSOLUTES, text)
    if absolutes:
        score -= min(0.3, 0.15 * len(absolutes))
        issues.append("абсолютные обобщения")

    loaded = _matches_any(_LOADED, text)
    if loaded:
        score -= min(0.3, 0.15 * len(loaded))
        issues.append("оценочная лексика")

    if text.lower().count(" и ") >= 3:
        score -= 0.1
        issues.append("возможная двойная формулировка")

    return max(0.0, min(1.0, score)), issues


def clarity_score(question: Question) -> tuple[float, list[str]]:
    """Оценить однозначность и грамотность вопроса."""
    score = 1.0
    issues: list[str] = []
    text = normalize_whitespace(question.text)

    if len(text) < 15:
        score -= 0.45
        issues.append("слишком короткая формулировка")
    if len(text) > 220:
        score -= 0.3
        issues.append("слишком длинная формулировка")
    if question.type in ("single_choice", "multi_choice", "open"):
        if not text.endswith("?"):
            score -= 0.2
            issues.append("нет вопросительного знака")
    if "и/или" in text.lower():
        score -= 0.2
        issues.append("неоднозначное «и/или»")
    if text.count("?") > 1:
        score -= 0.15
        issues.append("несколько вопросов в одном")

    return max(0.0, min(1.0, score)), issues


def evidence_matches(evidence: str, chunk_text: str) -> bool:
    """Проверить, что цитата-обоснование есть в тексте чанка."""
    if not evidence.strip():
        return False
    haystack = normalize_text(chunk_text)
    needle = normalize_text(evidence)
    if not needle:
        return False
    if needle in haystack:
        return True
    # Модель иногда добавляет многоточие или лишние слова в конце
    if len(needle) > 80 and needle[:80] in haystack:
        return True
    return False


def _option_issues(question: Question) -> tuple[list[str], list[str]]:
    """Вернуть (жёсткие, мягкие) проблемы вариантов ответа."""
    hard: list[str] = []
    soft: list[str] = []
    options = question.options

    if question.type == "single_choice":
        correct = sum(option.is_correct for option in options)
        if not 3 <= len(options) <= 5:
            hard.append("single_choice: нужно 3–5 вариантов")
        if correct != 1:
            hard.append("single_choice: должен быть ровно 1 правильный вариант")
    elif question.type == "multi_choice":
        correct = sum(option.is_correct for option in options)
        if not 4 <= len(options) <= 6:
            hard.append("multi_choice: нужно 4–6 вариантов")
        if not 2 <= correct <= 3:
            hard.append("multi_choice: нужно 2–3 правильных варианта")
    elif question.type == "scale":
        if not question.scale:
            hard.append("scale: не задана шкала")
        else:
            minimum = question.scale.get("min")
            maximum = question.scale.get("max")
            if not isinstance(minimum, int) or not isinstance(maximum, int) or minimum >= maximum:
                hard.append("scale: некорректные min/max")
            if not question.scale.get("labels"):
                hard.append("scale: нет подписей полюсов")
    elif question.type == "open":
        if not question.rubric:
            hard.append("open: нет критериев оценки")
    else:
        hard.append(f"неизвестный тип вопроса: {question.type}")

    if question.type in ("single_choice", "multi_choice"):
        normalized = [normalize_text(option.text) for option in options]
        if len(set(normalized)) != len(normalized):
            hard.append("дубли вариантов ответа")
        for left in range(len(options)):
            for right in range(left + 1, len(options)):
                ratio = difflib.SequenceMatcher(
                    None, normalized[left], normalized[right]
                ).ratio()
                if ratio >= 0.9:
                    hard.append("похожие варианты ответа")
                    break

        for option in options:
            lowered = option.text.lower()
            if any(phrase in lowered for phrase in _BANNED_OPTIONS):
                hard.append("запрещённая формулировка варианта")

        lengths = [len(option.text) for option in options if option.text.strip()]
        if lengths and max(lengths) > min(lengths) * 3:
            soft.append("сильный разброс длины вариантов")

    return hard, soft


def evaluate_rules(
    question: Question,
    chunk_text: str,
    *,
    min_neutrality: float = 0.6,
) -> Question:
    """Применить правила и заполнить scores/issues/valid у вопроса."""
    issues: list[str] = []

    grounding = evidence_matches(question.evidence, chunk_text)
    if not grounding:
        issues.append("цитата-обоснование не найдена в тексте")

    neutrality, neutrality_issues = neutrality_score(question.text)
    issues.extend(neutrality_issues)
    if neutrality < min_neutrality:
        issues.append("низкая нейтральность")

    clarity, clarity_issues = clarity_score(question)
    issues.extend(clarity_issues)

    hard, soft = _option_issues(question)
    issues.extend(hard)
    issues.extend(soft)

    question.scores = {
        "grounding": 1.0 if grounding else 0.0,
        "neutrality": round(neutrality, 3),
        "clarity": round(clarity, 3),
        "option_quality": 0.0 if hard else 1.0,
    }
    question.issues = issues
    question.valid = (
        grounding
        and not hard
        and neutrality >= min_neutrality
        and clarity >= 0.4
    )
    return question


def _apply_judge_result(question: Question, result: dict) -> None:
    """Обновить вопрос по ответу LLM-судьи."""
    if not result.get("answerable", True):
        question.issues.append("LLM-судья: нет ответа в тексте")
        question.valid = False

    judge_neutrality = result.get("neutrality")
    if isinstance(judge_neutrality, (int, float)):
        judge_neutrality = max(0.0, min(1.0, float(judge_neutrality)))
        question.scores["judge_neutrality"] = round(judge_neutrality, 3)
        question.scores["neutrality"] = round(
            min(question.scores.get("neutrality", 1.0), judge_neutrality), 3
        )
        if judge_neutrality < 0.6:
            question.issues.append("LLM-судья: низкая нейтральность")

    judge_clarity = result.get("clarity")
    if isinstance(judge_clarity, (int, float)):
        judge_clarity = max(0.0, min(1.0, float(judge_clarity)))
        question.scores["judge_clarity"] = round(judge_clarity, 3)
        question.scores["clarity"] = round(
            min(question.scores.get("clarity", 1.0), judge_clarity), 3
        )

    verdicts = result.get("option_verdicts")
    if isinstance(verdicts, list) and question.type in (
        "single_choice",
        "multi_choice",
    ):
        for option, verdict in zip(question.options, verdicts):
            if verdict in ("supported", "contradicted", "unclear"):
                option.verdict = verdict
            if option.is_correct and verdict == "supported":
                continue
            if option.is_correct and verdict != "supported":
                question.issues.append(
                    f"LLM-судья: верный вариант «{option.text}» не подтверждён"
                )
                question.valid = False
            if not option.is_correct and verdict == "supported":
                question.issues.append(
                    f"LLM-судья: дистрактор «{option.text}» подтверждается текстом"
                )
                question.valid = False

    for issue in result.get("issues", []) or []:
        issue_text = str(issue).strip()
        if issue_text:
            question.issues.append(f"LLM-судья: {issue_text}")
            if _HARD_JUDGE_ISSUE.search(issue_text):
                question.valid = False


def judge_questions(
    questions: list[Question],
    chunks_by_id: dict[str, str],
    client: ChatClient,
    *,
    batch_size: int = 2,
    max_tokens: int = 6000,
) -> list[Question]:
    """Проверить вопросы LLM-судьёй пачками; ошибки не ломают анализ.

    При ошибке на пачке пробует проверить каждый вопрос отдельно — это
    спасает от ``finish_reason=length`` у reasoning-моделей.
    """
    for start in range(0, len(questions), batch_size):
        batch = questions[start : start + batch_size]
        try:
            data = client.chat_json(
                build_judge_prompt(batch, chunks_by_id),
                temperature=0.0,
                max_tokens=max_tokens,
            )
        except Exception as error:  # noqa: BLE001
            logger.warning("Ошибка LLM-судьи: %s", error)
            if len(batch) > 1:
                judge_questions(
                    batch,
                    chunks_by_id,
                    client,
                    batch_size=1,
                    max_tokens=max_tokens,
                )
            continue

        results = data.get("results")
        if not isinstance(results, list):
            continue

        for question, result in zip(batch, results):
            if isinstance(result, dict):
                _apply_judge_result(question, result)

    return questions
