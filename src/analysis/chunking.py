"""Разбиение документа на чанки с сохранением ссылок на страницы."""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from ..ocr.models import DocumentResult, PageResult
from .models import Chunk, PageSpan

# Концы предложений: один или несколько знаков . ! ? …
_SENTENCE_END = re.compile(r"[.!?…]+")
# Пустая строка — жёсткая граница (абзац)
_PARAGRAPH_BREAK = re.compile(r"\n\s*\n")
# Сокращения, после которых точка не завершает предложение
_ABBREVIATIONS = {
    "т", "е", "д", "п", "г", "гг", "др", "рис", "табл", "стр", "см",
    "напр", "им", "проф", "ул", "кв", "руб", "млн", "млрд", "тыс",
    "т.е", "т.д", "т.п", "и.т.д", "и.т.п",
    "e.g", "i.e", "etc", "vs", "mr", "mrs", "ms", "dr", "prof",
    "inc", "ltd", "no",
}


@dataclass(frozen=True)
class ChunkingConfig:
    """Параметры разбиения на чанки.

    Attributes:
        max_chars: Целевой максимум символов в чанке.
        min_chars: Желаемый минимум; более короткие чанки по возможности
            склеиваются с соседними.
        overlap_chars: Сколько символов (целыми предложениями) повторять
            в начале следующего чанка.
        merge_short_pages: Склеивать ли короткие страницы с соседними.
        min_confidence: Если задано, страницы с OCR-уверенностью ниже
            порога пропускаются (0-100). None — не фильтровать.
    """

    max_chars: int = 2000
    min_chars: int = 400
    overlap_chars: int = 200
    merge_short_pages: bool = True
    min_confidence: float | None = None

    def __post_init__(self) -> None:
        if self.max_chars <= 0:
            raise ValueError("max_chars должен быть больше 0.")
        if self.min_chars < 0:
            raise ValueError("min_chars не может быть отрицательным.")
        if self.min_chars > self.max_chars:
            raise ValueError("min_chars не может быть больше max_chars.")
        if self.overlap_chars < 0:
            raise ValueError("overlap_chars не может быть отрицательным.")
        if self.overlap_chars >= self.max_chars:
            raise ValueError("overlap_chars должен быть меньше max_chars.")


def _is_abbreviation(text: str, dot_index: int) -> bool:
    """Проверить, что точка на позиции dot_index — часть сокращения."""
    match = re.search(
        r"([A-Za-zА-Яа-яЁё0-9]+(?:\.[A-Za-zА-Яа-яЁё0-9]+)*)\.$",
        text[: dot_index + 1],
    )
    if not match:
        return False
    token = match.group(1)
    if token.lower() in _ABBREVIATIONS:
        return True
    # Инициалы: одна заглавная буква перед точкой, например "И. Иванов"
    return len(token) == 1 and token.isalpha() and token.isupper()


def split_sentences(text: str) -> list[tuple[int, int]]:
    """Разбить текст на предложения и вернуть их диапазоны.

    Границы определяются по знакам ``. ! ? …`` с учётом сокращений и
    десятичных чисел; пустая строка считается жёсткой границей.
    Диапазоны возвращаются в координатах исходного текста.

    Args:
        text: Исходный текст страницы.

    Returns:
        Список пар ``(start, end)`` без пустых фрагментов.
    """
    if not text or not text.strip():
        return []

    boundaries: set[int] = {0, len(text)}
    for match in _PARAGRAPH_BREAK.finditer(text):
        boundaries.add(match.start())
        boundaries.add(match.end())

    for match in _SENTENCE_END.finditer(text):
        if _is_abbreviation(text, match.start()):
            continue

        end = match.end()
        next_index = end
        while next_index < len(text) and text[next_index].isspace():
            next_index += 1

        if next_index >= len(text):
            boundaries.add(len(text))
            continue

        # Десятичные числа: 3.14, 1.5
        if (
            match.start() > 0
            and text[match.start() - 1].isdigit()
            and text[next_index].isdigit()
        ):
            continue

        if (
            text[next_index].isupper()
            or text[next_index].isdigit()
            or text[next_index] in "«\"'([—–"
        ):
            boundaries.add(end)

    ordered = sorted(boundaries)
    spans: list[tuple[int, int]] = []
    for start, end in zip(ordered, ordered[1:]):
        while start < end and text[start].isspace():
            start += 1
        while end > start and text[end - 1].isspace():
            end -= 1
        if end > start:
            spans.append((start, end))
    return spans


def _hard_split(
    text: str, span: tuple[int, int], max_chars: int
) -> list[tuple[int, int]]:
    """Разбить слишком длинное предложение по границам слов."""
    start, end = span
    pieces: list[tuple[int, int]] = []
    position = start
    while end - position > max_chars:
        cut = position + max_chars
        space = text.rfind(" ", position + max_chars // 2, cut)
        if space > position:
            cut = space
        pieces.append((position, cut))
        position = cut
        while position < end and text[position].isspace():
            position += 1
    if position < end:
        pieces.append((position, end))
    return pieces


def _merge_small_groups(
    groups: list[tuple[int, int]], config: ChunkingConfig
) -> list[tuple[int, int]]:
    """Склеить слишком короткие группы предложений внутри страницы."""
    if len(groups) < 2:
        return groups

    limit = int(config.max_chars * 1.25)

    # Хвост страницы
    last_start, last_end = groups[-1]
    if last_end - last_start < config.min_chars:
        prev_start, _ = groups[-2]
        if last_end - prev_start <= limit:
            groups[-2] = (prev_start, last_end)
            groups.pop()

    # Начало страницы
    if len(groups) >= 2:
        first_start, first_end = groups[0]
        if first_end - first_start < config.min_chars:
            _, next_end = groups[1]
            if next_end - first_start <= limit:
                groups[0] = (first_start, next_end)
                groups.pop(1)

    return groups


def _group_spans(
    text: str,
    sentences: list[tuple[int, int]],
    config: ChunkingConfig,
) -> list[tuple[int, int]]:
    """Сгруппировать предложения страницы в диапазоны чанков."""
    if not sentences:
        return []

    groups: list[tuple[int, int]] = []
    current: list[tuple[int, int]] = []
    current_len = 0

    def emit() -> None:
        nonlocal current, current_len
        if not current:
            return
        groups.append((current[0][0], current[-1][1]))

        # Перекрытие: оставляем хвостовые предложения
        overlap: list[tuple[int, int]] = []
        overlap_len = 0
        for sentence in reversed(current):
            length = sentence[1] - sentence[0]
            if length > config.overlap_chars:
                break
            if overlap and overlap_len + length > config.overlap_chars:
                break
            overlap.insert(0, sentence)
            overlap_len += length
        current = overlap
        current_len = overlap_len

    for sentence in sentences:
        length = sentence[1] - sentence[0]
        if length > config.max_chars:
            emit()
            groups.extend(_hard_split(text, sentence, config.max_chars))
            current = []
            current_len = 0
            continue

        if current and current_len + length + 1 > config.max_chars:
            emit()
            # Если перекрытие не даёт влезть новому предложению — сбрасываем
            if current and current_len + length + 1 > config.max_chars:
                current = []
                current_len = 0

        current.append(sentence)
        current_len += length + 1

    if current:
        groups.append((current[0][0], current[-1][1]))

    return _merge_small_groups(groups, config)


def _page_chunks(page: PageResult, config: ChunkingConfig) -> list[Chunk]:
    """Собрать чанки одной страницы."""
    if (
        config.min_confidence is not None
        and page.confidence is not None
        and page.confidence < config.min_confidence
    ):
        return []

    text = page.raw_text if page.raw_text is not None else page.text
    if not text or not text.strip():
        return []

    sentences = split_sentences(text)
    groups = _group_spans(text, sentences, config)

    chunks: list[Chunk] = []
    for start, end in groups:
        while start < end and text[start].isspace():
            start += 1
        while end > start and text[end - 1].isspace():
            end -= 1
        if end <= start:
            continue
        chunks.append(
            Chunk(
                id="",
                text=text[start:end],
                spans=[PageSpan(page.page_number, start, end)],
                ocr_confidence=page.confidence,
            )
        )
    return chunks


def _min_confidence(*values: float | None) -> float | None:
    """Минимум по заданным уверенностям, игнорируя None."""
    present = [value for value in values if value is not None]
    return min(present) if present else None


def _can_merge(left: Chunk, right: Chunk, config: ChunkingConfig) -> bool:
    """Можно ли склеить два соседних чанка."""
    if left.page_end + 1 < right.page_start:
        return False
    return left.char_count + right.char_count + 2 <= int(config.max_chars * 1.25)


def _merge_into(target: Chunk, source: Chunk, *, prepend: bool = False) -> None:
    """Склеить source в target, сохранив spans и уверенность."""
    if prepend:
        target.text = source.text + "\n\n" + target.text
        target.spans = source.spans + target.spans
    else:
        target.text = target.text + "\n\n" + source.text
        target.spans = target.spans + source.spans
    target.ocr_confidence = _min_confidence(
        target.ocr_confidence, source.ocr_confidence
    )
    target.topic_ids = sorted(set(target.topic_ids) | set(source.topic_ids))


def _merge_short_chunks(chunks: list[Chunk], config: ChunkingConfig) -> list[Chunk]:
    """Склеить короткие чанки с соседними, если это возможно."""
    if not config.merge_short_pages:
        return chunks

    merged: list[Chunk] = []
    for chunk in chunks:
        if (
            merged
            and chunk.char_count < config.min_chars
            and _can_merge(merged[-1], chunk, config)
        ):
            _merge_into(merged[-1], chunk)
        else:
            merged.append(chunk)

    while (
        len(merged) > 1
        and merged[0].char_count < config.min_chars
        and _can_merge(merged[0], merged[1], config)
    ):
        first = merged.pop(0)
        _merge_into(merged[0], first, prepend=True)

    return merged


def chunk_document(
    result: DocumentResult, config: ChunkingConfig | None = None
) -> list[Chunk]:
    """Разбить документ на чанки с привязкой к страницам.

    Использует ``raw_text`` страницы, если он есть (точные смещения), иначе
    очищенный ``text`` (например, для OCR-страниц). Чанки не выходят за
    пределы страницы, кроме случая склейки коротких страниц — тогда
    ``spans`` содержит диапазоны с обеих страниц.

    Args:
        result: Результат обработки PDF.
        config: Параметры разбиения; по умолчанию ``ChunkingConfig()``.

    Returns:
        Список чанков с последовательными id.
    """
    config = config or ChunkingConfig()

    chunks: list[Chunk] = []
    for page in result.pages:
        chunks.extend(_page_chunks(page, config))

    chunks = _merge_short_chunks(chunks, config)

    for index, chunk in enumerate(chunks, start=1):
        chunk.id = f"chunk-{index:04d}"

    return chunks


def chunk_pdf(
    pdf_path: str | Path, config: ChunkingConfig | None = None
) -> list[Chunk]:
    """Обработать PDF и разбить его на чанки.

    Args:
        pdf_path: Путь к PDF-файлу.
        config: Параметры разбиения.

    Returns:
        Список чанков.
    """
    from ..ocr.pipeline import process_pdf

    return chunk_document(process_pdf(pdf_path), config)


def main() -> int:
    """CLI: обработать PDF и вывести чанки в JSON."""
    parser = argparse.ArgumentParser(
        description="Разбить PDF на чанки с ссылками на страницы."
    )
    parser.add_argument("path", help="Путь к PDF-файлу.")
    parser.add_argument("--out", help="Путь к выходному JSON (по умолчанию stdout).")
    parser.add_argument("--max-chars", type=int, default=2000)
    parser.add_argument("--min-chars", type=int, default=400)
    parser.add_argument("--overlap-chars", type=int, default=200)
    parser.add_argument(
        "--min-confidence",
        type=float,
        default=None,
        help="Пропускать OCR-страницы с уверенностью ниже порога.",
    )
    args = parser.parse_args()

    try:
        from ..ocr.pipeline import process_pdf

        result = process_pdf(args.path)
        config = ChunkingConfig(
            max_chars=args.max_chars,
            min_chars=args.min_chars,
            overlap_chars=args.overlap_chars,
            min_confidence=args.min_confidence,
        )
        chunks = chunk_document(result, config)
    except (OSError, ValueError) as error:
        print(f"Ошибка: {error}", file=sys.stderr)
        return 1

    payload = {
        "file_name": result.file_name,
        "chunk_count": len(chunks),
        "chunks": [chunk.to_dict() for chunk in chunks],
    }
    output = json.dumps(payload, ensure_ascii=False, indent=2)

    if args.out:
        Path(args.out).write_text(output, encoding="utf-8")
    else:
        print(output)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
