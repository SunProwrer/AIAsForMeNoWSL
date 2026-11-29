"""Анализ текста: чанки, темы, понятия и генерация вопросов."""

from .chunking import ChunkingConfig, chunk_document, chunk_pdf, split_sentences
from .generate import GenerationConfig, generate_questions
from .llm import LLMClient, LLMConfig, LLMError, make_client
from .models import (
    AnswerOption,
    Chunk,
    Concept,
    EvidenceRef,
    PageSpan,
    Question,
    QuestionSet,
    SourceBundle,
    SourcePage,
    Topic,
)
from .rank import deduplicate, question_score, select_questions
from .topics import extract_topics
from .validate import evaluate_rules, judge_questions

__all__ = [
    "ChunkingConfig",
    "chunk_document",
    "chunk_pdf",
    "split_sentences",
    "GenerationConfig",
    "generate_questions",
    "LLMClient",
    "LLMConfig",
    "LLMError",
    "make_client",
    "AnswerOption",
    "Chunk",
    "Concept",
    "EvidenceRef",
    "PageSpan",
    "Question",
    "QuestionSet",
    "SourceBundle",
    "SourcePage",
    "Topic",
    "deduplicate",
    "question_score",
    "select_questions",
    "extract_topics",
    "evaluate_rules",
    "judge_questions",
    "AnalysisConfig",
    "analyze_document",
    "analyze_pdf",
]

_LAZY = {"AnalysisConfig", "analyze_document", "analyze_pdf"}


def __getattr__(name: str):
    """Ленивый импорт pipeline, чтобы не было RuntimeWarning при -m."""
    if name in _LAZY:
        from . import pipeline

        return getattr(pipeline, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
