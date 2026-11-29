"""Поиск evidence и привязка цитат к исходным страницам."""

from __future__ import annotations

import re

from .models import Chunk, CoordinateSpace, EvidenceRef, PageSpan, SourcePage
from .utils import normalize_text

_WORD_OR_SPACE_RE = re.compile(r"[\w\s]", re.UNICODE)


def _normalize_with_mapping(text: str) -> tuple[str, list[int]]:
    """Нормализовать текст, сохранив индекс каждого символа в источнике.

    Правила соответствуют :func:`normalize_text`: casefold, удаление
    пунктуации и схлопывание пробелов. Пробельный символ добавляется только
    между двумя сохранёнными словами, поэтому начальные и конечные пробелы не
    попадают в результат.
    """
    normalized: list[str] = []
    positions: list[int] = []
    pending_space: int | None = None

    for index, char in enumerate(text):
        for lowered in char.casefold():
            if lowered.isspace():
                if normalized:
                    pending_space = index
                continue
            if _WORD_OR_SPACE_RE.fullmatch(lowered) is None:
                continue
            if pending_space is not None and normalized:
                normalized.append(" ")
                positions.append(pending_space)
            pending_space = None
            normalized.append(lowered)
            positions.append(index)

    return "".join(normalized), positions


def _exact_matches(
    evidence: str,
    text: str,
    *,
    page_number: int,
    coordinate_space: CoordinateSpace,
    offset: int,
) -> list[EvidenceRef]:
    refs: list[EvidenceRef] = []
    start = 0
    while True:
        index = text.find(evidence, start)
        if index < 0:
            break
        refs.append(
            EvidenceRef(
                page_number=page_number,
                char_start=offset + index,
                char_end=offset + index + len(evidence),
                coordinate_space=coordinate_space,
                match_type="exact",
            )
        )
        start = index + len(evidence)
    return refs


def _normalized_matches(
    evidence: str,
    text: str,
    *,
    page_number: int,
    coordinate_space: CoordinateSpace,
    offset: int,
) -> list[EvidenceRef]:
    normalized_haystack, positions = _normalize_with_mapping(text)
    normalized_needle = normalize_text(evidence)
    if not normalized_needle or not normalized_haystack:
        return []

    refs: list[EvidenceRef] = []
    start = 0
    while True:
        index = normalized_haystack.find(normalized_needle, start)
        if index < 0:
            break
        end = index + len(normalized_needle)
        refs.append(
            EvidenceRef(
                page_number=page_number,
                char_start=offset + positions[index],
                char_end=offset + positions[end - 1] + 1,
                coordinate_space=coordinate_space,
                match_type="normalized",
            )
        )
        start = end
    return refs


def locate_evidence_in_text(
    evidence: str,
    text: str,
    *,
    page_number: int = 1,
    coordinate_space: CoordinateSpace = "page_text",
    offset: int = 0,
) -> list[EvidenceRef]:
    """Найти все полные вхождения цитаты: сначала exact, затем normalized."""
    evidence = evidence.strip()
    if not evidence or not text:
        return []
    exact = _exact_matches(
        evidence,
        text,
        page_number=page_number,
        coordinate_space=coordinate_space,
        offset=offset,
    )
    if exact:
        return exact
    return _normalized_matches(
        evidence,
        text,
        page_number=page_number,
        coordinate_space=coordinate_space,
        offset=offset,
    )


def locate_evidence(
    evidence: str,
    chunk: Chunk,
    pages: dict[int, SourcePage],
) -> list[EvidenceRef]:
    """Привязать первое полное вхождение evidence к spans чанка.

    Поиск выполняется в том же ``chunk.text``, который видит генератор. Если
    цитата пересекает границу spans или страниц, возвращается упорядоченный
    список диапазонов её частей. Это не набор альтернативных вхождений.
    """
    reconstructed_parts: list[str] = []
    segments: list[tuple[int, int, PageSpan, SourcePage]] = []
    cursor = 0
    for span in chunk.spans:
        page = pages.get(span.page_number)
        if page is None:
            continue
        text = page.text[span.char_start : span.char_end]
        if reconstructed_parts:
            cursor += 2
        reconstructed_parts.append(text)
        segments.append((cursor, cursor + len(text), span, page))
        cursor += len(text)

    if "\n\n".join(reconstructed_parts) == chunk.text:
        matches = locate_evidence_in_text(evidence, chunk.text)
        if not matches:
            return []
        match = matches[0]
        refs: list[EvidenceRef] = []
        for segment_start, segment_end, span, page in segments:
            start = max(match.char_start, segment_start)
            end = min(match.char_end, segment_end)
            if start >= end:
                continue
            source_start = span.char_start + start - segment_start
            source_end = span.char_start + end - segment_start
            refs.append(
                EvidenceRef(
                    page_number=span.page_number,
                    char_start=source_start,
                    char_end=source_end,
                    coordinate_space=page.coordinate_space,
                    match_type=match.match_type,
                )
            )
        return refs

    # Защитный fallback для вручную сконструированного несогласованного Chunk.
    for match_type in ("exact", "normalized"):
        matches = []
        for span in chunk.spans:
            page = pages.get(span.page_number)
            if page is None:
                continue
            segment = page.text[span.char_start : span.char_end]
            found = locate_evidence_in_text(
                evidence,
                segment,
                page_number=span.page_number,
                coordinate_space=page.coordinate_space,
                offset=span.char_start,
            )
            matches.extend(
                ref for ref in found if ref.match_type == match_type
            )
        if matches:
            return matches[:1]
    return []
