"""Небольшие общие утилиты анализа текста."""

from __future__ import annotations

import re
from typing import Sequence, TypeVar

T = TypeVar("T")

_WHITESPACE_RE = re.compile(r"\s+")
_NON_WORD_RE = re.compile(r"[^\w\s]")


def normalize_whitespace(text: str) -> str:
    """Схлопнуть все пробельные символы в один пробел."""
    return _WHITESPACE_RE.sub(" ", text).strip()


def normalize_text(text: str) -> str:
    """Нормализовать текст: Unicode casefold, без пунктуации.

    Пробелы схлопываются повторно после удаления пунктуации, иначе
    ``"NPS = A"`` и ``"NPS A"`` дают разное число пробелов. Casefold также
    используется при построении offsets evidence, чтобы нормализация цитаты и
    источника совпадала для Unicode.
    """
    cleaned = _NON_WORD_RE.sub("", normalize_whitespace(text).casefold())
    return normalize_whitespace(cleaned)


def select_evenly(items: Sequence[T], limit: int) -> list[T]:
    """Равномерно выбрать не более ``limit`` элементов."""
    if limit <= 0 or len(items) <= limit:
        return list(items)
    step = len(items) / limit
    return [items[int(index * step)] for index in range(limit)]
