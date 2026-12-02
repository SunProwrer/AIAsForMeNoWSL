"""Демонстрация задачи #24, все изменения в PostgreSQL откатываются.

Запуск из корня: python3 -m src.db.demo_source_links
Не вызывает LLM и не читает реальные PDF.
"""

import json
from uuid import uuid4

from sqlalchemy import select

from src.analysis.chunking import ChunkingConfig, chunk_document
from src.analysis.models import AnswerOption, Question, QuestionSet
from src.ocr.models import DocumentResult, PageResult

from .connection import SessionLocal
from .models import DocumentPage
from .repositories.questions import create_manual_question
from .services.source_links import (
    get_question_sources, import_analysis_result, link_question_to_page,
)


def main() -> None:
    page1 = "В исследовании отмечается, что удобство доставки влияет на выбор магазина."
    page2 = "Респонденты также обращают внимание на стоимость доставки."
    extracted = DocumentResult(
        file_name="demo_sources.pdf",
        pages=[
            PageResult(page_number=1, text=page1, raw_text=page1,
                       source="text_layer"),
            PageResult(page_number=2, text=page2, source="ocr", confidence=92.5),
        ],
    )

    # В реальном приложении используют config.chunking ИЗ того же
    # AnalysisConfig, который был передан analyze_document().
    config = ChunkingConfig(max_chars=400, min_chars=200)
    chunks = chunk_document(extracted, config)
    assert chunks

    generated = Question(
        id="q-0001", type="single_choice",
        text="Влияет ли удобство доставки на выбор магазина?",
        page_refs=chunks[0].pages, chunk_id=chunks[0].id,
        evidence="удобство доставки влияет на выбор магазина",
        options=[
            AnswerOption(id="o1", text="Да", is_correct=True),
            AnswerOption(id="o2", text="Нет", is_correct=False),
        ],
    )
    qset = QuestionSet(
        document={"file_name": extracted.file_name, "pages": len(extracted.pages)},
        questions=[generated],
        meta={"mode": "sociology", "language": "ru", "model": "demo",
              "prompt_version": "demo"},
    )

    with SessionLocal() as db:
        try:
            info = import_analysis_result(
                db, document_result=extracted,
                storage_path=f"demo://task24/{uuid4()}.pdf",
                question_set=qset, chunks=chunks,
            )
            q_id = info["question_ids"]["q-0001"]
            print("Сгенерированный вопрос:", q_id)
            print(json.dumps(get_question_sources(db, question_id=q_id),
                             ensure_ascii=False, indent=2))

            manual = create_manual_question(
                db, text="Что важнее при доставке?", question_type_code="single_choice",
                options=["Стоимость", "Скорость"],
            )
            page = db.scalar(select(DocumentPage).where(
                DocumentPage.document_id == info["document_id"],
                DocumentPage.page_number == 2,
            ))
            link_question_to_page(
                db, question_id=manual.id, document_page_id=page.id,
                evidence="обращают внимание на стоимость доставки",
            )
            print("\nРучной вопрос:", manual.id)
            print(json.dumps(get_question_sources(db, question_id=manual.id),
                             ensure_ascii=False, indent=2))
        finally:
            db.rollback()
    print("\nROLLBACK: БД осталась без изменений.")


if __name__ == "__main__":
    main()
