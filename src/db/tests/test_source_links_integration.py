"""Тесты на реальном PostgreSQL, откат в конце. RUN_DB_TESTS=1 python3 -m pytest ..."""

import os
import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from src.db.services.source_links import (
    get_question_sources, import_analysis_result, link_question_to_page,
    save_chunks, save_document_result, save_generation_run,
    unlink_question_source, evidence_status,
)
from src.db.models import DocumentPage, DocumentChunk, QuestionSource, Question
from src.db.repositories.questions import create_manual_question

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_DB_TESTS") != "1", reason="Задайте RUN_DB_TESTS=1 для PostgreSQL",
)


def _data():
    # Первая страница с текстовым слоем, вторая — OCR; обе сцепляются одним чанком.
    raw1 = "Большинство покупателей обращают внимание на цену."
    raw2 = "Качество обслуживания также влияет на выбор."
    document = SimpleNamespace(
        file_name="task24_test.pdf",
        pages=[
            SimpleNamespace(page_number=1, text=raw1, raw_text=raw1, source="text_layer", confidence=None),
            SimpleNamespace(page_number=2, text=raw2, raw_text=None, source="ocr", confidence=88.5),
        ],
    )
    chunk = SimpleNamespace(
        id="chunk-0001", text=raw1 + "\n\n" + raw2,
        spans=[SimpleNamespace(page_number=1, char_start=0, char_end=len(raw1)),
               SimpleNamespace(page_number=2, char_start=0, char_end=len(raw2))],
        ocr_confidence=88.5,
    )
    question = SimpleNamespace(
        id="q-0001", type="single_choice", text="Что влияет на выбор покупателей?",
        page_refs=[1, 2], chunk_id="chunk-0001", evidence="внимание на цену",
        options=[SimpleNamespace(id="o1", text="Цена", is_correct=True, verdict="supported"),
                 SimpleNamespace(id="o2", text="Другое", is_correct=False, verdict="unclear")],
        scale=None, rubric=[], scores={"grounding": 1.0}, issues=[], valid=True, topic_id=None,
    )
    qset = SimpleNamespace(
        document={"file_name": "task24_test.pdf", "pages": 2},
        questions=[question], topics=[], concepts=[],
        meta={"mode": "sociology", "language": "ru", "model": "fake", "prompt_version": "test"},
    )
    return document, chunk, qset


def _session():
    from src.db.connection import SessionLocal
    return SessionLocal()


def test_import_from_b_and_evidence_review():
    result, chunk, qset = _data()
    with _session() as db:
        try:
            info = import_analysis_result(
                db, document_result=result,
                storage_path=f"task24://{uuid.uuid4()}.pdf",
                question_set=qset, chunks=[chunk],
            )
            question_id = info["question_ids"]["q-0001"]
            assert info["citation_statuses"]["q-0001"] == "exact"
            entries = get_question_sources(db, question_id=question_id)
            assert len(entries) == 1
            item = entries[0]
            assert item["kind"] == "chunk"
            assert item["file_name"] == "task24_test.pdf"
            assert item["external_chunk_id"] == "chunk-0001"
            assert [x["page_number"] for x in item["spans"]] == [1, 2]
            assert item["spans"][1]["ocr_confidence"] == 88.5
            assert item["evidence_status"] == "exact"
            saved = db.get(Question, question_id)
            assert saved.origin == "generated"
            assert saved.generation_run_id == info["generation_run_id"]
            unlink_question_source(db, question_id=question_id, source_id=item["source_id"])
            assert get_question_sources(db, question_id=question_id) == []
        finally:
            db.rollback()


def test_manual_page_link_and_offsets():
    result, _, _ = _data()
    with _session() as db:
        try:
            doc = save_document_result(db, document_result=result,
                                       storage_path=f"task24://{uuid.uuid4()}.pdf")
            page = db.scalar(select(DocumentPage).where(
                DocumentPage.document_id == doc.id, DocumentPage.page_number == 1))
            question = create_manual_question(db, text="Влияет ли цена на выбор?",
                                               question_type_code="single_choice",
                                               options=["Да", "Нет"])
            link = link_question_to_page(db, question_id=question.id,
                                         document_page_id=page.id,
                                         evidence="обращают внимание на цену")
            assert link.start_offset is not None
            record = get_question_sources(db, question_id=question.id)[0]
            assert record["spans"][0]["excerpt"] == "обращают внимание на цену"
            assert record["evidence_status"] == "exact"
            with pytest.raises(ValueError, match="не совпадает"):
                link_question_to_page(db, question_id=question.id,
                                      document_page_id=page.id,
                                      evidence="несуществующая цитата", start_offset=0, end_offset=10)
        finally:
            db.rollback()


def test_reject_stale_chunks_before_storage():
    result, chunk, qset = _data()
    with _session() as db:
        try:
            doc = save_document_result(db, document_result=result,
                                       storage_path=f"task24://{uuid.uuid4()}.pdf")
            run = save_generation_run(db, document_id=doc.id, result_meta=qset.meta)
            bad_chunk = SimpleNamespace(id="chunk-0001", text="испорчен",
                                        spans=chunk.spans, ocr_confidence=None)
            with pytest.raises(ValueError, match="не совпадает"):
                save_chunks(db, run_id=run.id, chunks=[bad_chunk])
            assert db.scalars(select(DocumentChunk).where(
                DocumentChunk.generation_run_id == run.id)).all() == []
        finally:
            db.rollback()


def test_reject_mismatch_question_page_refs():
    result, chunk, qset = _data()
    qset.questions[0].page_refs = [1]  # Во входных данных B неверная ссылка
    with _session() as db:
        try:
            with pytest.raises(ValueError, match="page_refs"):
                import_analysis_result(db, document_result=result,
                                       storage_path=f"task24://{uuid.uuid4()}.pdf",
                                       question_set=qset, chunks=[chunk])
        finally:
            db.rollback()


def test_preserve_unverified_evidence_for_human_review():
    result, chunk, qset = _data()
    qset.questions[0].evidence = "Несуществующая в документе цитата"
    with _session() as db:
        try:
            info = import_analysis_result(db, document_result=result,
                                          storage_path=f"task24://{uuid.uuid4()}.pdf",
                                          question_set=qset, chunks=[chunk])
            assert info["citation_statuses"]["q-0001"] == "unverified"
            entries = get_question_sources(db, question_id=info["question_ids"]["q-0001"])
            assert entries[0]["evidence_status"] == "unverified"
        finally:
            db.rollback()
