"""Полный конвейер: PDF → чанки → темы → вопросы → проверка → JSON."""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from ..ocr.models import DocumentResult
from ..ocr.pipeline import process_pdf
from .chunking import ChunkingConfig, chunk_document
from .generate import DEFAULT_MIX, GenerationConfig, generate_questions
from .llm import ChatClient, LLMError, make_client
from .models import QuestionSet, QuestionType
from .prompts import PROMPT_VERSION
from .rank import select_questions
from .topics import extract_topics
from .validate import evaluate_rules, judge_questions

logger = logging.getLogger(__name__)


@dataclass
class AnalysisConfig:
    """Настройки анализа и генерации.

    Attributes:
        mode: Режим промптов — "marketing" или "sociology".
        total_questions: Сколько итоговых вопросов вернуть.
        mix: Желаемое распределение по типам.
        language: Язык вопросов.
        use_judge: Проверять ли вопросы LLM-судьёй.
        max_chunks: Сколько чанков использовать для тем и генерации.
        seed: Сид для детерминированного распределения типов.
        min_neutrality: Минимальная допустимая нейтральность.
        chunking: Параметры разбиения на чанки.
        generation_max_tokens: Лимит токенов на генерацию.
    """

    mode: str = "marketing"
    total_questions: int = 12
    mix: dict[QuestionType, int] = field(
        default_factory=lambda: dict(DEFAULT_MIX)
    )
    language: str = "ru"
    use_judge: bool = True
    max_chunks: int = 4
    seed: int = 0
    min_neutrality: float = 0.6
    chunking: ChunkingConfig = field(default_factory=ChunkingConfig)
    generation_max_tokens: int = 3500


def analyze_document(
    result: DocumentResult,
    *,
    config: AnalysisConfig | None = None,
    client: ChatClient | None = None,
) -> QuestionSet:
    """Проанализировать документ и сгенерировать вопросы.

    Args:
        result: Результат обработки PDF (``DocumentResult``).
        config: Настройки анализа.
        client: Клиент LLM; по умолчанию создаётся из окружения.

    Returns:
        ``QuestionSet`` с темами, понятиями и отобранными вопросами.
    """
    config = config or AnalysisConfig()
    if config.mode not in ("marketing", "sociology"):
        raise ValueError("mode должен быть 'marketing' или 'sociology'.")
    client = client or make_client()

    started = time.monotonic()
    chunks = chunk_document(result, config.chunking)

    document_meta = {
        "file_name": result.file_name,
        "pages": len(result.pages),
    }
    if not chunks:
        return QuestionSet(
            document=document_meta,
            meta={
                "mode": config.mode,
                "prompt_version": PROMPT_VERSION,
                "chunks": 0,
                "generated": 0,
                "selected": 0,
                "elapsed_seconds": round(time.monotonic() - started, 2),
            },
        )

    topics, concepts = extract_topics(
        chunks, client, language=config.language, max_chunks=config.max_chunks
    )
    topics_by_chunk: dict[str, list[str]] = {}
    for topic in topics:
        for chunk_id in topic.chunk_ids:
            topics_by_chunk.setdefault(chunk_id, []).append(topic.title)

    generation_config = GenerationConfig(
        total_questions=config.total_questions,
        mix=config.mix,
        language=config.language,
        max_chunks=config.max_chunks,
        seed=config.seed,
        max_tokens=config.generation_max_tokens,
    )
    candidates = generate_questions(
        chunks,
        client,
        mode=config.mode,
        config=generation_config,
        topics_by_chunk=topics_by_chunk,
    )

    chunks_by_id = {chunk.id: chunk.text for chunk in chunks}
    for question in candidates:
        evaluate_rules(
            question,
            chunks_by_id.get(question.chunk_id, ""),
            min_neutrality=config.min_neutrality,
        )

    if config.use_judge and candidates:
        judge_questions(
            [question for question in candidates if question.valid],
            chunks_by_id,
            client,
        )

    selected = select_questions(
        candidates, total=config.total_questions, mix=config.mix
    )
    for index, question in enumerate(selected, start=1):
        question.id = f"q-{index:04d}"

    model = getattr(getattr(client, "config", None), "model", None)
    meta = {
        "mode": config.mode,
        "language": config.language,
        "model": model,
        "prompt_version": PROMPT_VERSION,
        "chunks": len(chunks),
        "generated": len(candidates),
        "valid": sum(1 for question in candidates if question.valid),
        "selected": len(selected),
        "use_judge": config.use_judge,
        "elapsed_seconds": round(time.monotonic() - started, 2),
    }
    usage = getattr(client, "usage", None)
    if usage:
        meta["usage"] = dict(usage)

    return QuestionSet(
        document=document_meta,
        questions=selected,
        topics=topics,
        concepts=concepts,
        meta=meta,
    )


def analyze_pdf(
    pdf_path: str | Path,
    *,
    config: AnalysisConfig | None = None,
    client: ChatClient | None = None,
) -> QuestionSet:
    """Обработать PDF (текст + OCR) и сгенерировать вопросы."""
    return analyze_document(
        process_pdf(pdf_path), config=config, client=client
    )


def main() -> int:
    """CLI: PDF → JSON с темами и вопросами."""
    parser = argparse.ArgumentParser(
        description="Анализ PDF и генерация вопросов (маркетинг/социология)."
    )
    parser.add_argument("path", help="Путь к PDF-файлу.")
    parser.add_argument(
        "--mode", choices=("marketing", "sociology"), default="marketing"
    )
    parser.add_argument("--questions", type=int, default=12)
    parser.add_argument("--language", default="ru")
    parser.add_argument("--max-chunks", type=int, default=4)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--min-neutrality", type=float, default=0.6)
    parser.add_argument(
        "--no-judge", action="store_true", help="Не вызывать LLM-судью."
    )
    parser.add_argument("--out", help="Путь к выходному JSON.")
    args = parser.parse_args()

    logging.basicConfig(level=logging.WARNING, format="%(levelname)s: %(message)s")
    config = AnalysisConfig(
        mode=args.mode,
        total_questions=args.questions,
        language=args.language,
        use_judge=not args.no_judge,
        max_chunks=args.max_chunks,
        seed=args.seed,
        min_neutrality=args.min_neutrality,
    )

    try:
        question_set = analyze_pdf(args.path, config=config)
    except (OSError, ValueError, LLMError) as error:
        print(f"Ошибка: {error}", file=sys.stderr)
        return 1

    output = question_set.to_json(indent=2)
    if args.out:
        Path(args.out).write_text(output, encoding="utf-8")
        print(
            f"Готово: {len(question_set.questions)} вопросов → {args.out}",
            file=sys.stderr,
        )
    else:
        print(output)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
