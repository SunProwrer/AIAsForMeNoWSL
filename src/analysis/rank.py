"""Дедупликация, оценка и отбор итоговых вопросов."""

from __future__ import annotations

import difflib
import re
from collections import Counter

from .models import Question, QuestionType
from .utils import normalize_text

_WEIGHTS = {
    "grounding": 0.35,
    "neutrality": 0.25,
    "clarity": 0.2,
    "option_quality": 0.2,
}


def question_score(question: Question) -> float:
    """Взвешенная оценка качества вопроса от 0 до 1."""
    return sum(
        weight * float(question.scores.get(key, 0.0))
        for key, weight in _WEIGHTS.items()
    )


def _words(text: str) -> set[str]:
    """Множество слов для сравнения перестановок."""
    return set(re.findall(r"\w+", normalize_text(text)))


def _is_duplicate(
    left: str, right: str, threshold: float, word_threshold: float = 0.8
) -> bool:
    ratio = difflib.SequenceMatcher(None, left, right).ratio()
    if ratio >= threshold:
        return True
    left_words = _words(left)
    right_words = _words(right)
    if not left_words or not right_words:
        return False
    jaccard = len(left_words & right_words) / len(left_words | right_words)
    return jaccard >= word_threshold


def deduplicate(
    questions: list[Question], *, threshold: float = 0.85
) -> list[Question]:
    """Убрать смысловые дубли, оставив вопросы с лучшей оценкой.

    Сравнение идёт по нормализованному тексту через
    ``difflib.SequenceMatcher`` и по пересечению множеств слов
    (ловит перестановки слов).
    """
    ordered = sorted(questions, key=question_score, reverse=True)
    kept: list[Question] = []
    kept_normalized: list[str] = []

    for question in ordered:
        normalized = normalize_text(question.text)
        if not normalized:
            continue
        duplicate = False
        for existing in kept_normalized:
            if _is_duplicate(normalized, existing, threshold):
                duplicate = True
                break
        if duplicate:
            continue
        kept.append(question)
        kept_normalized.append(normalized)

    return kept


def _quotas(
    total: int, mix: dict[QuestionType, int]
) -> dict[QuestionType, int]:
    """Пересчитать микс под нужное общее количество."""
    mix_total = sum(value for value in mix.values() if value > 0)
    if total <= 0 or mix_total <= 0:
        return {}
    quotas = {
        question_type: int(round(total * count / mix_total))
        for question_type, count in mix.items()
        if count > 0
    }
    while sum(quotas.values()) > total:
        largest = max(quotas, key=quotas.get)
        quotas[largest] -= 1
    return {key: value for key, value in quotas.items() if value > 0}


def select_questions(
    questions: list[Question],
    *,
    total: int,
    mix: dict[QuestionType, int],
) -> list[Question]:
    """Отобрать лучшие валидные вопросы с соблюдением микса типов."""
    if total <= 0:
        return []

    for question in questions:
        question.scores["total"] = round(question_score(question), 3)

    candidates = [question for question in questions if question.valid]
    candidates = deduplicate(candidates)
    candidates.sort(key=question_score, reverse=True)

    quotas = _quotas(total, mix)
    counts: Counter[str] = Counter()
    selected: list[Question] = []
    selected_ids: set[int] = set()

    for question in candidates:
        if len(selected) >= total:
            break
        if counts[question.type] < quotas.get(question.type, 0):
            selected.append(question)
            selected_ids.add(id(question))
            counts[question.type] += 1

    # Добираем лучшими из оставшихся, если квоты не заполнились
    for question in candidates:
        if len(selected) >= total:
            break
        if id(question) not in selected_ids:
            selected.append(question)
            selected_ids.add(id(question))
            counts[question.type] += 1

    return selected[:total]
