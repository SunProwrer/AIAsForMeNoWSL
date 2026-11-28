"""Выделение тем и ключевых понятий документа."""

from __future__ import annotations

import logging
import re
from collections import Counter

from .llm import ChatClient
from .models import Chunk, Concept, Topic
from .prompts import build_topics_prompt

logger = logging.getLogger(__name__)

_STOPWORDS = {
    "этот", "эта", "это", "эти", "который", "которая", "которое", "которые",
    "также", "только", "более", "менее", "очень", "может", "можно", "нужно",
    "должен", "должна", "должно", "чтобы", "потому", "поэтому", "когда",
    "если", "либо", "через", "между", "после", "перед", "среди", "около",
    "свой", "своя", "своё", "свои", "весь", "вся", "всё", "все", "каждый",
    "данный", "данная", "данное", "данные", "которых", "которым", "которой",
    "the", "and", "for", "with", "that", "this", "from", "are", "was",
    "were", "will", "would", "can", "could", "should", "have", "has",
    "had", "not", "but", "you", "your", "they", "their", "there", "into",
    "about", "which", "when", "where", "what", "how", "why", "than",
}

_WORD_RE = re.compile(r"[A-Za-zА-Яа-яЁё]{5,}")


def _select_chunks(chunks: list[Chunk], limit: int) -> list[Chunk]:
    """Равномерно выбрать не более limit чанков для промпта."""
    if limit <= 0 or len(chunks) <= limit:
        return chunks
    step = len(chunks) / limit
    return [chunks[int(index * step)] for index in range(limit)]


def _pages_for(chunk_ids: list[str], chunks_by_id: dict[str, Chunk]) -> list[int]:
    pages: set[int] = set()
    for chunk_id in chunk_ids:
        chunk = chunks_by_id.get(chunk_id)
        if chunk is not None:
            pages.update(chunk.pages)
    return sorted(pages)


def _parse_topics(data: dict, chunks: list[Chunk]) -> list[Topic]:
    chunks_by_id = {chunk.id: chunk for chunk in chunks}
    topics: list[Topic] = []
    seen: set[str] = set()

    raw_topics = data.get("topics")
    if not isinstance(raw_topics, list):
        return topics

    for index, raw in enumerate(raw_topics, start=1):
        if not isinstance(raw, dict):
            continue
        title = str(raw.get("title", "")).strip()
        if not title or title.lower() in seen:
            continue
        seen.add(title.lower())

        chunk_ids = [
            str(value)
            for value in raw.get("chunk_ids", [])
            if str(value) in chunks_by_id
        ]
        keywords = [
            str(value).strip()
            for value in raw.get("keywords", [])
            if str(value).strip()
        ]
        topics.append(
            Topic(
                id=str(raw.get("id") or f"t{index}"),
                title=title,
                description=str(raw.get("description", "")).strip(),
                keywords=keywords,
                pages=_pages_for(chunk_ids, chunks_by_id),
                chunk_ids=chunk_ids,
            )
        )
    return topics


def _parse_concepts(data: dict, chunks: list[Chunk]) -> list[Concept]:
    chunks_by_id = {chunk.id: chunk for chunk in chunks}
    concepts: list[Concept] = []
    seen: set[str] = set()

    raw_concepts = data.get("concepts")
    if not isinstance(raw_concepts, list):
        return concepts

    for raw in raw_concepts:
        if not isinstance(raw, dict):
            continue
        term = str(raw.get("term", "")).strip()
        if not term or term.lower() in seen:
            continue
        seen.add(term.lower())

        chunk_ids = [
            str(value)
            for value in raw.get("chunk_ids", [])
            if str(value) in chunks_by_id
        ]
        concepts.append(
            Concept(
                term=term,
                definition=str(raw.get("definition", "")).strip(),
                pages=_pages_for(chunk_ids, chunks_by_id),
                chunk_ids=chunk_ids,
            )
        )
    return concepts


def _fallback_topics(chunks: list[Chunk]) -> list[Topic]:
    """Простое выделение ключевых слов без LLM."""
    counter: Counter[str] = Counter()
    for chunk in chunks:
        for word in _WORD_RE.findall(chunk.text.lower()):
            if word not in _STOPWORDS:
                counter[word] += 1

    keywords = [word for word, _ in counter.most_common(12)]
    if not keywords:
        return []

    pages = sorted({page for chunk in chunks for page in chunk.pages})
    return [
        Topic(
            id="t1",
            title="Основные темы",
            description="Ключевые слова, выделенные частотным анализом.",
            keywords=keywords,
            pages=pages,
            chunk_ids=[chunk.id for chunk in chunks],
        )
    ]


def extract_topics(
    chunks: list[Chunk],
    client: ChatClient,
    *,
    language: str = "ru",
    max_chunks: int = 10,
) -> tuple[list[Topic], list[Concept]]:
    """Выделить темы и понятия; при ошибке LLM — вернуть fallback-темы.

    Args:
        chunks: Чанки документа.
        client: Клиент LLM.
        language: Язык результата.
        max_chunks: Сколько чанков отправлять в промпт.

    Returns:
        Кортеж (темы, понятия).
    """
    if not chunks:
        return [], []

    selected = _select_chunks(chunks, max_chunks)
    try:
        data = client.chat_json(
            build_topics_prompt(selected, language),
            temperature=0.2,
            max_tokens=6000,
        )
        topics = _parse_topics(data, chunks)
        concepts = _parse_concepts(data, chunks)
        if topics or concepts:
            return topics, concepts
        logger.warning("LLM не вернула темы, использую частотный fallback.")
    except Exception as error:  # noqa: BLE001 - не ломаем весь анализ
        logger.warning("Ошибка выделения тем: %s", error)

    return _fallback_topics(chunks), []
