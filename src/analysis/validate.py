"""Проверка вопросов: качество, нейтральность, варианты ответа."""

from __future__ import annotations

import difflib
import logging
import math
import re

from .evidence import locate_evidence, locate_evidence_in_text
from .llm import ChatClient
from .models import Chunk, Question, QuestionPurpose, SourcePage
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
    r"дублир|повтор|составн|двойн|несколько вопросов|double|наводящ|"
    r"оценочн|неоднозначн|сенситивн|социально одобряем",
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
    """Проверить полное exact/normalized вхождение цитаты в текст чанка."""
    return bool(locate_evidence_in_text(evidence, chunk_text))


def _option_issues(
    question: Question, purpose: QuestionPurpose
) -> tuple[list[str], list[str]]:
    """Вернуть (жёсткие, мягкие) проблемы схемы и вариантов ответа."""
    hard: list[str] = list(question.parse_errors)
    soft: list[str] = []
    options = question.options

    if question.type == "single_choice":
        if len(options) != 4:
            hard.append("single_choice: нужно ровно 4 варианта")
    elif question.type == "multi_choice":
        if not 5 <= len(options) <= 6:
            hard.append("multi_choice: нужно 5–6 вариантов")
    elif question.type == "scale":
        if options:
            hard.append("scale: options должен быть пустым")
        if not question.scale:
            hard.append("scale: не задана шкала")
        else:
            minimum = question.scale.get("min")
            maximum = question.scale.get("max")
            labels = question.scale.get("labels")
            if type(minimum) is not int or type(maximum) is not int:
                hard.append("scale: min/max должны быть целыми")
            elif (minimum, maximum) != (1, 5):
                hard.append("scale: поддерживается диапазон 1–5")
            if not isinstance(labels, dict) or any(
                not isinstance(labels.get(str(value)), str)
                or not labels[str(value)].strip()
                for value in (1, 5)
            ):
                hard.append("scale: нужны непустые строковые labels для 1 и 5")
    elif question.type == "open":
        if options:
            hard.append("open: options должен быть пустым")
        if len(question.rubric) != 3:
            hard.append("open: нужно ровно 3 критерия rubric")
        elif any(
            not isinstance(criterion, str) or not criterion.strip()
            for criterion in question.rubric
        ):
            hard.append("open: rubric должен содержать непустые строки")
        elif len({normalize_text(criterion) for criterion in question.rubric}) != 3:
            hard.append("open: критерии rubric не должны повторяться")
    else:
        hard.append(f"неизвестный тип вопроса: {question.type}")

    if question.type in ("single_choice", "multi_choice"):
        if purpose == "knowledge_check":
            if any(type(option.is_correct) is not bool for option in options):
                hard.append("knowledge_check: is_correct должен быть boolean")
            correct = sum(option.is_correct is True for option in options)
            if question.type == "single_choice" and correct != 1:
                hard.append("single_choice: должен быть ровно 1 правильный вариант")
            if question.type == "multi_choice" and not 2 <= correct <= 3:
                hard.append("multi_choice: нужно 2–3 правильных варианта")
        elif purpose == "survey":
            if any(option.is_correct is not None for option in options):
                hard.append("survey: is_correct должен быть null")
        else:
            hard.append(f"неизвестное назначение вопроса: {purpose}")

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

    if purpose == "survey":
        educational_markers = (
            "согласно фрагменту",
            "согласно тексту",
            "по фрагменту документа",
            "что указано в документе",
            "что говорится в тексте",
        )
        if any(marker in question.text.lower() for marker in educational_markers):
            hard.append("survey: формулировка проверяет знание документа")

    return hard, soft


def evaluate_rules(
    question: Question,
    chunk_text: str,
    *,
    purpose: QuestionPurpose | None = None,
    min_neutrality: float = 0.6,
    chunk: Chunk | None = None,
    source_pages: dict[int, SourcePage] | None = None,
) -> Question:
    """Проверить вопрос и при возможности записать точные evidence refs."""
    issues: list[str] = []
    purpose = purpose or question.purpose
    question.purpose = purpose

    if chunk is not None and source_pages is not None:
        evidence_refs = locate_evidence(question.evidence, chunk, source_pages)
        grounding = bool(evidence_refs)
        grounding_score = max(
            (1.0 if ref.match_type == "exact" else 0.9 for ref in evidence_refs),
            default=0.0,
        )
    else:
        evidence_refs = []
        grounding = evidence_matches(question.evidence, chunk_text)
        grounding_score = 1.0 if grounding else 0.0
    question.evidence_refs = evidence_refs
    if not grounding:
        issues.append("цитата-обоснование не найдена в тексте")

    neutrality, neutrality_issues = neutrality_score(question.text)
    issues.extend(neutrality_issues)
    if neutrality < min_neutrality:
        issues.append("низкая нейтральность")

    clarity, clarity_issues = clarity_score(question)
    issues.extend(clarity_issues)

    hard, soft = _option_issues(question, purpose)
    issues.extend(hard)
    issues.extend(soft)

    question.scores = {
        "grounding": grounding_score,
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


def _required_score(result: dict, key: str) -> float:
    value = result.get(key)
    if (
        type(value) not in (int, float)
        or not math.isfinite(value)
        or not 0.0 <= float(value) <= 1.0
    ):
        raise ValueError(f"поле {key} должно быть числом от 0 до 1")
    return float(value)


def _validate_judge_result(
    question: Question, result: dict, purpose: QuestionPurpose
) -> None:
    """Проверить обязательные поля ответа судьи до его применения."""
    _required_score(result, "neutrality")
    _required_score(result, "clarity")
    if type(result.get("evidence_supported")) is not bool:
        raise ValueError("поле evidence_supported должно быть boolean")
    issues = result.get("issues")
    if not isinstance(issues, list) or any(
        not isinstance(issue, str) for issue in issues
    ):
        raise ValueError("поле issues должно быть списком строк")
    verdicts = result.get("option_verdicts")
    if not isinstance(verdicts, list):
        raise ValueError("поле option_verdicts должно быть списком")

    if purpose == "knowledge_check":
        if type(result.get("answerable")) is not bool:
            raise ValueError("поле answerable должно быть boolean")
        if question.type in ("single_choice", "multi_choice"):
            if len(verdicts) != len(question.options) or any(
                verdict not in ("supported", "contradicted", "unclear")
                for verdict in verdicts
            ):
                raise ValueError("нужен корректный verdict для каждого варианта")
        elif verdicts:
            raise ValueError("для scale/open option_verdicts должен быть пустым")
    elif purpose == "survey":
        _required_score(result, "source_relevance")
        _required_score(result, "methodological_quality")
        if verdicts:
            raise ValueError("для survey option_verdicts должен быть пустым")
    else:
        raise ValueError(f"неизвестное назначение: {purpose}")


def _apply_judge_result(
    question: Question,
    result: dict,
    *,
    purpose: QuestionPurpose,
    min_neutrality: float,
    min_clarity: float,
) -> None:
    """Применить предварительно проверенный ответ LLM-судьи."""
    if not result["evidence_supported"]:
        question.issues.append("LLM-судья: evidence не подтверждает вопрос")
        question.valid = False
    if purpose == "knowledge_check" and not result["answerable"]:
        question.issues.append("LLM-судья: нет ответа в тексте")
        question.valid = False

    judge_neutrality = _required_score(result, "neutrality")
    question.scores["judge_neutrality"] = round(judge_neutrality, 3)
    question.scores["neutrality"] = round(
        min(question.scores.get("neutrality", 1.0), judge_neutrality), 3
    )
    if judge_neutrality < min_neutrality:
        question.issues.append("LLM-судья: низкая нейтральность")
        question.valid = False

    judge_clarity = _required_score(result, "clarity")
    question.scores["judge_clarity"] = round(judge_clarity, 3)
    question.scores["clarity"] = round(
        min(question.scores.get("clarity", 1.0), judge_clarity), 3
    )
    if judge_clarity < min_clarity:
        question.issues.append("LLM-судья: низкая ясность")
        question.valid = False

    if purpose == "survey":
        for key in ("source_relevance", "methodological_quality"):
            score = _required_score(result, key)
            question.scores[f"judge_{key}"] = round(score, 3)
            if score < 0.6:
                question.issues.append(f"LLM-судья: низкое значение {key}")
                question.valid = False

    if purpose == "knowledge_check" and question.type in (
        "single_choice",
        "multi_choice",
    ):
        for option, verdict in zip(question.options, result["option_verdicts"]):
            option.verdict = verdict
            if option.is_correct is True and verdict == "supported":
                continue
            if option.is_correct is True:
                question.issues.append(
                    f"LLM-судья: верный вариант «{option.text}» не подтверждён"
                )
                question.valid = False
            if option.is_correct is False and verdict == "supported":
                question.issues.append(
                    f"LLM-судья: дистрактор «{option.text}» подтверждается текстом"
                )
                question.valid = False

    for issue_text in result["issues"]:
        issue_text = issue_text.strip()
        if issue_text:
            question.issues.append(f"LLM-судья: {issue_text}")
            if _HARD_JUDGE_ISSUE.search(issue_text):
                question.valid = False
    question.review_status = "reviewed"


def judge_questions(
    questions: list[Question],
    chunks_by_id: dict[str, str],
    client: ChatClient,
    *,
    mode: str = "marketing",
    purpose: QuestionPurpose | None = None,
    batch_size: int = 2,
    max_tokens: int = 6000,
    min_neutrality: float = 0.6,
    min_clarity: float = 0.4,
) -> list[Question]:
    """Проверить вопросы пачками; непроверенные вопросы не отбираются."""
    if batch_size <= 0:
        raise ValueError("batch_size должен быть больше 0")
    purposes = {question.purpose for question in questions}
    if len(purposes) > 1:
        raise ValueError("нельзя смешивать purpose в одном вызове судьи")
    inferred_purpose = next(iter(purposes), "knowledge_check")
    if purpose is not None and purposes and purpose != inferred_purpose:
        raise ValueError("purpose аргумента не совпадает с purpose вопросов")
    purpose = inferred_purpose

    def fail(batch: list[Question], error: Exception) -> None:
        logger.warning("Ошибка LLM-судьи: %s", error)
        detail = str(error).replace("\n", " ")[:200]
        for question in batch:
            question.review_status = "failed"
            question.valid = False
            question.issues.append(
                f"LLM-судья: проверка не выполнена ({detail})"
            )

    def run(batch: list[Question]) -> None:
        for question in batch:
            question.review_status = "pending"
        try:
            data = client.chat_json(
                build_judge_prompt(
                    batch, chunks_by_id, mode=mode, purpose=purpose
                ),
                temperature=0.0,
                max_tokens=max_tokens,
            )
            raw_results = data.get("results")
            if not isinstance(raw_results, list):
                raise ValueError("results должен быть списком")
            expected_ids = {f"q{index}" for index in range(1, len(batch) + 1)}
            if any(not isinstance(result, dict) for result in raw_results):
                raise ValueError("каждый результат должен быть объектом")
            result_by_id = {
                result.get("id"): result for result in raw_results
            }
            if len(result_by_id) != len(raw_results) or set(result_by_id) != expected_ids:
                raise ValueError("ID результатов не совпадают с ID вопросов")
            for index, question in enumerate(batch, start=1):
                result = result_by_id[f"q{index}"]
                _validate_judge_result(question, result, purpose)
        except Exception as error:  # noqa: BLE001 - изолируем ошибки пачки
            if len(batch) > 1:
                for question in batch:
                    run([question])
            else:
                fail(batch, error)
            return

        for index, question in enumerate(batch, start=1):
            _apply_judge_result(
                question,
                result_by_id[f"q{index}"],
                purpose=purpose,
                min_neutrality=min_neutrality,
                min_clarity=min_clarity,
            )

    for start in range(0, len(questions), batch_size):
        run(questions[start : start + batch_size])
    return questions
