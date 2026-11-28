"""Модели анализа текста: чанки, темы, понятия и вопросы."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Literal

QuestionType = Literal["single_choice", "multi_choice", "scale", "open"]
QuestionMode = Literal["marketing", "sociology"]
OptionVerdict = Literal["supported", "contradicted", "unclear"]


@dataclass(frozen=True)
class PageSpan:
    """Диапазон символов внутри текста одной страницы.

    Attributes:
        page_number: Номер страницы (с 1).
        char_start: Начало диапазона (включительно).
        char_end: Конец диапазона (не включая).
    """

    page_number: int
    char_start: int
    char_end: int

    def to_dict(self) -> dict:
        """Преобразовать диапазон в словарь."""
        return {
            "page_number": self.page_number,
            "char_start": self.char_start,
            "char_end": self.char_end,
        }


@dataclass
class Chunk:
    """Фрагмент документа с привязкой к страницам.

    Attributes:
        id: Идентификатор чанка, например "chunk-0001".
        text: Текст фрагмента.
        spans: Диапазоны внутри страниц, из которых собран фрагмент.
        ocr_confidence: Минимальная уверенность OCR среди страниц чанка
            (0-100) или None, если все страницы с текстовым слоем.
        topic_ids: Идентификаторы тем, к которым отнесён чанк.
    """

    id: str
    text: str
    spans: list[PageSpan]
    ocr_confidence: float | None = None
    topic_ids: list[str] = field(default_factory=list)

    @property
    def char_count(self) -> int:
        """Количество символов в тексте чанка."""
        return len(self.text)

    @property
    def page_start(self) -> int:
        """Первая страница чанка (0, если диапазонов нет)."""
        return min((span.page_number for span in self.spans), default=0)

    @property
    def page_end(self) -> int:
        """Последняя страница чанка (0, если диапазонов нет)."""
        return max((span.page_number for span in self.spans), default=0)

    @property
    def pages(self) -> list[int]:
        """Уникальные номера страниц чанка по возрастанию."""
        return sorted({span.page_number for span in self.spans})

    def to_dict(self) -> dict:
        """Преобразовать чанк в словарь."""
        return {
            "id": self.id,
            "text": self.text,
            "char_count": self.char_count,
            "page_start": self.page_start,
            "page_end": self.page_end,
            "pages": self.pages,
            "spans": [span.to_dict() for span in self.spans],
            "ocr_confidence": self.ocr_confidence,
            "topic_ids": list(self.topic_ids),
        }


@dataclass
class Topic:
    """Тема документа.

    Attributes:
        id: Идентификатор темы.
        title: Короткое название.
        description: Описание/определение темы.
        keywords: Ключевые слова темы.
        pages: Страницы, где встречается тема.
        chunk_ids: Чанки, относящиеся к теме.
    """

    id: str
    title: str
    description: str = ""
    keywords: list[str] = field(default_factory=list)
    pages: list[int] = field(default_factory=list)
    chunk_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        """Преобразовать тему в словарь."""
        return asdict(self)


@dataclass
class Concept:
    """Ключевое понятие документа.

    Attributes:
        term: Термин.
        definition: Определение, если найдено в тексте.
        pages: Страницы, где встречается понятие.
        chunk_ids: Чанки, где встречается понятие.
    """

    term: str
    definition: str = ""
    pages: list[int] = field(default_factory=list)
    chunk_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        """Преобразовать понятие в словарь."""
        return asdict(self)


@dataclass
class AnswerOption:
    """Вариант ответа на вопрос.

    Attributes:
        id: Идентификатор варианта.
        text: Текст варианта.
        is_correct: Является ли вариант правильным.
        verdict: Результат проверки по тексту (для дистракторов и верных).
    """

    id: str
    text: str
    is_correct: bool
    verdict: OptionVerdict | None = None

    def to_dict(self) -> dict:
        """Преобразовать вариант в словарь."""
        return asdict(self)


@dataclass
class Question:
    """Сгенерированный вопрос.

    Attributes:
        id: Идентификатор вопроса.
        type: Тип вопроса.
        text: Формулировка вопроса.
        page_refs: Страницы, к которым относится вопрос.
        chunk_id: Чанк-источник.
        evidence: Дословная цитата из текста, обосновывающая вопрос.
        options: Варианты ответа (для single/multi).
        scale: Параметры шкалы (для scale).
        rubric: Критерии оценки (для open).
        topic_id: Тема вопроса.
        scores: Оценки качества (grounding, neutrality, clarity и т.п.).
        issues: Найденные проблемы.
        valid: Прошёл ли вопрос проверки и может попасть в результат.
    """

    id: str
    type: QuestionType
    text: str
    page_refs: list[int]
    chunk_id: str
    evidence: str = ""
    options: list[AnswerOption] = field(default_factory=list)
    scale: dict | None = None
    rubric: list[str] = field(default_factory=list)
    topic_id: str | None = None
    scores: dict[str, float] = field(default_factory=dict)
    issues: list[str] = field(default_factory=list)
    valid: bool = True

    def to_dict(self) -> dict:
        """Преобразовать вопрос в словарь."""
        return asdict(self)


@dataclass
class QuestionSet:
    """Результат анализа документа и генерации вопросов.

    Attributes:
        document: Метаданные документа (file_name, pages).
        questions: Отобранные вопросы.
        topics: Темы документа.
        concepts: Ключевые понятия.
        meta: Режим, модель, версия промптов, пороги и т.п.
    """

    document: dict
    questions: list[Question] = field(default_factory=list)
    topics: list[Topic] = field(default_factory=list)
    concepts: list[Concept] = field(default_factory=list)
    meta: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        """Преобразовать результат в словарь."""
        return asdict(self)

    def to_json(self, **kwargs) -> str:
        """Сериализовать результат в JSON-строку.

        Args:
            **kwargs: Аргументы ``json.dumps``.
        """
        return json.dumps(self.to_dict(), ensure_ascii=False, **kwargs)
