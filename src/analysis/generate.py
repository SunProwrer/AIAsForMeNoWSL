"""Генерация вопросов разных типов по чанкам документа."""

from __future__ import annotations

import logging
import random
from dataclasses import dataclass, field

from .llm import ChatClient
from .models import AnswerOption, Chunk, Question, QuestionType
from .prompts import build_generation_prompt
from .utils import select_evenly

logger = logging.getLogger(__name__)

DEFAULT_MIX: dict[QuestionType, int] = {
    "single_choice": 6,
    "multi_choice": 3,
    "scale": 2,
    "open": 1,
}


@dataclass
class GenerationConfig:
    """Параметры генерации вопросов.

    Attributes:
        total_questions: Сколько вопросов нужно получить.
        mix: Желаемое распределение по типам (счётчики).
        language: Язык вопросов.
        max_chunks: Сколько чанков использовать как источники.
        seed: Сид для детерминированного распределения типов.
        max_tokens: Лимит токенов ответа на один запрос.
        temperature: Температура генерации.
    """

    total_questions: int = 12
    mix: dict[QuestionType, int] = field(
        default_factory=lambda: dict(DEFAULT_MIX)
    )
    language: str = "ru"
    max_chunks: int = 4
    seed: int = 0
    max_tokens: int = 3500
    temperature: float = 0.4


def _make_slots(
    total: int, mix: dict[QuestionType, int], seed: int
) -> list[QuestionType]:
    """Составить список типов вопросов нужной длины."""
    if total <= 0:
        return []

    mix_total = sum(value for value in mix.values() if value > 0)
    if mix_total <= 0:
        mix = {"single_choice": 1}
        mix_total = 1

    slots: list[QuestionType] = []
    for question_type, count in mix.items():
        if count <= 0:
            continue
        scaled = round(total * count / mix_total)
        slots.extend([question_type] * max(0, scaled))

    # Подгоняем длину: убираем лишние или добавляем single_choice
    slots = slots[:total]
    while len(slots) < total:
        slots.append("single_choice")

    random.Random(seed).shuffle(slots)
    return slots


def _parse_questions(
    data: dict, chunk: Chunk, question_type: QuestionType, limit: int
) -> list[Question]:
    """Преобразовать ответ LLM в модели Question."""
    raw_questions = data.get("questions")
    if not isinstance(raw_questions, list):
        return []

    questions: list[Question] = []
    for raw in raw_questions[:limit]:
        if not isinstance(raw, dict):
            continue
        text = str(raw.get("text", "")).strip()
        if not text:
            continue

        options: list[AnswerOption] = []
        raw_options = raw.get("options")
        if isinstance(raw_options, list):
            for index, raw_option in enumerate(raw_options, start=1):
                if not isinstance(raw_option, dict):
                    continue
                option_text = str(raw_option.get("text", "")).strip()
                if not option_text:
                    continue
                options.append(
                    AnswerOption(
                        id=f"o{index}",
                        text=option_text,
                        is_correct=bool(raw_option.get("is_correct", False)),
                    )
                )

        scale = raw.get("scale")
        if not isinstance(scale, dict):
            scale = None

        rubric = [
            str(value).strip()
            for value in raw.get("rubric", [])
            if str(value).strip()
        ] if isinstance(raw.get("rubric"), list) else []

        questions.append(
            Question(
                id="",
                type=question_type,
                text=text,
                page_refs=list(chunk.pages),
                chunk_id=chunk.id,
                evidence=str(raw.get("evidence", "")).strip(),
                options=options,
                scale=scale,
                rubric=rubric,
            )
        )
    return questions


def generate_for_chunk(
    chunk: Chunk,
    *,
    mode: str,
    question_type: QuestionType,
    count: int,
    language: str,
    client: ChatClient,
    topics: list[str] | None = None,
    max_tokens: int = 3500,
    temperature: float = 0.4,
) -> list[Question]:
    """Сгенерировать вопросы одного типа по одному чанку.

    При обрыве по ``max_tokens`` пробует повторить с увеличенным лимитом,
    затем — по одному вопросу. Ошибка LLM не прерывает весь анализ.
    """
    if count <= 0:
        return []

    messages = build_generation_prompt(
        mode=mode,
        question_type=question_type,
        count=count,
        language=language,
        chunk=chunk,
        topics=topics,
    )
    budgets = [max_tokens, min(max_tokens * 2, 6000)]

    for attempt, budget in enumerate(budgets, start=1):
        try:
            data = client.chat_json(
                messages, temperature=temperature, max_tokens=budget
            )
        except Exception as error:  # noqa: BLE001 - не ломаем весь документ
            logger.warning(
                "Ошибка генерации (%s, %s), попытка %d/%d: %s",
                chunk.id,
                question_type,
                attempt,
                len(budgets),
                error,
            )
            if attempt < len(budgets):
                continue
            if count > 1:
                logger.warning(
                    "Повторяю (%s, %s) по одному вопросу.",
                    chunk.id,
                    question_type,
                )
                results: list[Question] = []
                for _ in range(count):
                    results.extend(
                        generate_for_chunk(
                            chunk,
                            mode=mode,
                            question_type=question_type,
                            count=1,
                            language=language,
                            client=client,
                            topics=topics,
                            max_tokens=budgets[-1],
                            temperature=temperature,
                        )
                    )
                return results
            return []

        return _parse_questions(data, chunk, question_type, count)

    return []


def generate_questions(
    chunks: list[Chunk],
    client: ChatClient,
    *,
    mode: str,
    config: GenerationConfig | None = None,
    topics_by_chunk: dict[str, list[str]] | None = None,
) -> list[Question]:
    """Сгенерировать набор вопросов по документу.

    Типы распределяются по выбранным чанкам детерминированно (seed), затем
    на каждую пару «чанк + тип» делается один запрос к LLM.

    Args:
        chunks: Чанки документа.
        client: Клиент LLM.
        mode: "marketing" или "sociology".
        config: Параметры генерации.
        topics_by_chunk: Названия тем по chunk_id для подсказки модели.

    Returns:
        Список вопросов-кандидатов (без проверки и ранжирования).
    """
    config = config or GenerationConfig()
    if not chunks:
        return []

    selected = select_evenly(chunks, config.max_chunks)
    slots = _make_slots(config.total_questions, config.mix, config.seed)

    assignments: dict[tuple[str, QuestionType], int] = {}
    for index, question_type in enumerate(slots):
        chunk = selected[index % len(selected)]
        key = (chunk.id, question_type)
        assignments[key] = assignments.get(key, 0) + 1

    chunks_by_id = {chunk.id: chunk for chunk in selected}
    topics_by_chunk = topics_by_chunk or {}

    questions: list[Question] = []
    for (chunk_id, question_type), count in assignments.items():
        chunk = chunks_by_id[chunk_id]
        questions.extend(
            generate_for_chunk(
                chunk,
                mode=mode,
                question_type=question_type,
                count=count,
                language=config.language,
                client=client,
                topics=topics_by_chunk.get(chunk_id),
                max_tokens=config.max_tokens,
                temperature=config.temperature,
            )
        )

    return questions
