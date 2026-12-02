"""Задача #24: надёжная привязка вопросов к PDF-источникам.

Используется поверх существующих ORM-моделей PostgreSQL v2 (18 таблиц).
Никаких CREATE TABLE, commit() или изменения существующих классов.

Интерфейсы совместимы с src.ocr.models и src.analysis.models (29.11.2026).
Объекты этих модулей можно передавать напрямую; для тестов поддерживаются dict.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (
    ChunkSpan, Document, DocumentChunk, DocumentPage, GenerationConcept,
    GenerationRun, GenerationTopic, Question, QuestionOption, QuestionSource,
    TopicChunk, ConceptChunk,
)

_MISSING = object()
_VALID_TYPES = {"single_choice", "multi_choice", "scale", "open"}


def _get(obj: Any, name: str, default: Any = _MISSING) -> Any:
    if isinstance(obj, Mapping):
        if name in obj:
            return obj[name]
    elif hasattr(obj, name):
        return getattr(obj, name)
    if default is not _MISSING:
        return default
    raise ValueError(f"Не хватает обязательного поля {name!r}")


def _required(session: Session, model: type, pk: int, title: str) -> Any:
    value = session.get(model, pk)
    if value is None:
        raise LookupError(f"{title} #{pk} не найден")
    return value


def _page_text(page: DocumentPage) -> str:
    # Chunking в потоке B использует именно это правило.
    return page.raw_text if page.raw_text is not None else page.page_text


def _normalize(s: str) -> str:
    """Та же базовая нормализация, что у B: пробелы, lowercase, пунктуация."""
    clean_spaces = re.sub(r"\s+", " ", s).strip().lower()
    return re.sub(r"[^\w\s]", "", clean_spaces)


def evidence_status(evidence: str, content: str) -> str:
    """Статус проверки цитаты: exact/normalized/partial/unverified/missing.

    partial означает только совпадение первых 80 нормализованных символов;
    это НЕ подтверждение всей цитаты. В интерфейсе требуется ручная проверка.
    """
    evidence = (evidence or "").strip()
    if not evidence:
        return "missing"
    if evidence in content:
        return "exact"
    needle, haystack = _normalize(evidence), _normalize(content)
    if needle and needle in haystack:
        return "normalized"
    if len(needle) > 80 and needle[:80] in haystack:
        return "partial"
    return "unverified"


def _to_dict_meta(obj: Any) -> dict:
    if obj is None:
        return {}
    if not isinstance(obj, Mapping):
        raise ValueError("QuestionSet.meta должен быть словарём")
    return dict(obj)


def save_document_result(
    session: Session, *, document_result: Any, storage_path: str,
) -> Document:
    """Сохраняет страницы A с raw_text, важным для смещений B.

    Повторный вызов для того же storage_path допустим, только если все
    сохранённые страницы полностью совпадают (версионирование не теряем).
    НЕ копирует PDF на диск: путь должен указывать на уже сохранённый файл.
    """
    if not isinstance(storage_path, str) or not storage_path.strip():
        raise ValueError("storage_path должен быть непустым")
    file_name = str(_get(document_result, "file_name"))
    pages = list(_get(document_result, "pages"))
    if not file_name.strip():
        raise ValueError("Имя документа пустое")
    seen: set[int] = set()
    prepared: list[dict[str, Any]] = []
    for p in pages:
        n = _get(p, "page_number")
        if not isinstance(n, int) or isinstance(n, bool) or n < 1 or n in seen:
            raise ValueError(f"Неверный или повторяющийся номер страницы: {n}")
        seen.add(n)
        source = _get(p, "source")
        if source not in {"ocr", "text_layer"}:
            raise ValueError(f"Неверный источник страницы {n}: {source}")
        confidence = _get(p, "confidence", None)
        if source == "text_layer" and confidence is not None:
            raise ValueError("Для страницы с text_layer confidence должен быть NULL")
        if confidence is not None and not 0 <= float(confidence) <= 100:
            raise ValueError("OCR confidence должен быть 0..100")
        page_text = str(_get(p, "text"))
        raw_text = _get(p, "raw_text", None)
        prepared.append(dict(page_number=n, page_text=page_text,
                             raw_text=raw_text, source=source,
                             confidence=confidence,
                             char_count=len(page_text)))

    existing = session.scalar(select(Document).where(Document.storage_path == storage_path))
    if existing is not None:
        previous = list(session.scalars(
            select(DocumentPage).where(DocumentPage.document_id == existing.id)
        ))
        prev_by_no = {p.page_number: p for p in previous}
        if existing.file_name != file_name or set(prev_by_no) != seen:
            raise ValueError("Документ по этому пути уже существует с иным содержимым")
        for p in prepared:
            old = prev_by_no[p["page_number"]]
            for key in ("page_text", "raw_text", "source"):
                if getattr(old, key) != p[key]:
                    raise ValueError("Исходный документ изменился: нужен новый storage_path")
            prev_conf = float(old.confidence) if old.confidence is not None else None
            new_conf = round(float(p["confidence"]), 2) if p["confidence"] is not None else None
            if prev_conf != new_conf:
                raise ValueError("Изменился OCR результат: нужен новый storage_path")
        return existing

    doc = Document(file_name=file_name, storage_path=storage_path, processing_status="completed")
    session.add(doc)
    session.flush()
    for p in prepared:
        session.add(DocumentPage(document_id=doc.id, **p))
    session.flush()
    return doc


def save_generation_run(session: Session, *, document_id: int,
                        result_meta: Mapping[str, Any],
                        config: Mapping[str, Any] | None = None) -> GenerationRun:
    _required(session, Document, document_id, "Документ")
    meta = _to_dict_meta(result_meta)
    mode = str(meta.get("mode", ""))
    if mode not in {"marketing", "sociology"}:
        raise ValueError("В meta должен быть mode=marketing или sociology")
    run = GenerationRun(
        document_id=document_id,
        mode=mode,
        language=str(meta.get("language") or "ru"),
        model_name=meta.get("model"),
        prompt_version=meta.get("prompt_version"),
        config=dict(config or {}),
        result_meta=meta,
        status="running",
    )
    session.add(run)
    session.flush()
    return run


def save_chunks(session: Session, *, run_id: int, chunks: Sequence[Any]) -> dict[str, int]:
    """Сохраняет чанки и точные PageSpan; возвращает B chunk_id -> DB chunk.id.

    Важно передать ИМЕННО чанки из того же разбиения/конфигурации, что и B.
    При расхождении char_start/char_end и raw_text операция отклоняется.
    """
    run = _required(session, GenerationRun, run_id, "Запуск генерации")
    if run.status != "running":
        raise ValueError("Чанки можно записывать только пока запуск running")
    pages = list(session.scalars(select(DocumentPage).where(DocumentPage.document_id == run.document_id)))
    page_map = {p.page_number: p for p in pages}
    seen: set[str] = set()
    prepared = []
    for chunk in chunks:
        external_id = str(_get(chunk, "id"))
        chunk_text = str(_get(chunk, "text"))
        if not external_id.strip() or len(external_id) > 64 or external_id in seen:
            raise ValueError(f"Неправильный или повторяющийся chunk_id: {external_id}")
        seen.add(external_id)
        if not chunk_text.strip():
            raise ValueError(f"Пустой текст чанка {external_id}")
        spans = list(_get(chunk, "spans"))
        if not spans:
            raise ValueError(f"У чанка {external_id} нет PageSpan")
        spans_data = []
        parts = []
        for span in spans:
            page_number = _get(span, "page_number")
            page = page_map.get(page_number)
            if page is None:
                raise ValueError(f"Для чанка {external_id} не сохранена страница {page_number}")
            start, end = _get(span, "char_start"), _get(span, "char_end")
            raw = _page_text(page)
            if (not isinstance(start, int) or isinstance(start, bool) or
                not isinstance(end, int) or isinstance(end, bool) or
                not 0 <= start < end <= len(raw)):
                raise ValueError(f"Недопустимый PageSpan {external_id}, стр. {page_number}")
            parts.append(raw[start:end])
            spans_data.append((page.id, start, end))
        # B собирает multi-page chunk именно через '\n\n'.
        if "\n\n".join(parts) != chunk_text:
            raise ValueError(f"Текст {external_id} не совпадает с исходными PageSpan")
        confidence = _get(chunk, "ocr_confidence", None)
        if confidence is not None and not 0 <= float(confidence) <= 100:
            raise ValueError(f"OCR confidence у чанка {external_id} вне диапазона")
        prepared.append((external_id, chunk_text, confidence, spans_data))

    existing_count = session.scalar(select(DocumentChunk.id).where(
        DocumentChunk.generation_run_id == run_id).limit(1))
    if existing_count is not None:
        raise ValueError("Для этого запуска чанки уже сохранены")

    ids: dict[str, int] = {}
    for ext_id, content, confidence, spans_data in prepared:
        saved = DocumentChunk(
            generation_run_id=run_id, external_chunk_id=ext_id,
            chunk_text=content, ocr_confidence=confidence,
        )
        session.add(saved)
        session.flush()
        ids[ext_id] = saved.id
        for i, (page_id, start, end) in enumerate(spans_data, start=1):
            session.add(ChunkSpan(
                chunk_id=saved.id, document_page_id=page_id,
                span_order=i, char_start=start, char_end=end,
            ))
    session.flush()
    return ids


def link_question_to_page(
    session: Session, *, question_id: int, document_page_id: int,
    evidence: str = "", start_offset: int | None = None,
    end_offset: int | None = None,
) -> QuestionSource:
    """Ручная привязка к странице, если есть точное совпадение — сохраняет offsets."""
    question = _required(session, Question, question_id, "Вопрос")
    page = _required(session, DocumentPage, document_page_id, "Страница")
    if question.generation_run_id is not None:
        run = _required(session, GenerationRun, question.generation_run_id, "Запуск")
        if run.document_id != page.document_id:
            raise ValueError("Страница принадлежит другому документу")
    text = _page_text(page)
    if (start_offset is None) != (end_offset is None):
        raise ValueError("Необходимо указать обе границы фрагмента")
    if start_offset is not None:
        if not (0 <= start_offset < end_offset <= len(text)):
            raise ValueError("Смещения выходят за границы текста страницы")
        excerpt = text[start_offset:end_offset]
        if evidence and excerpt != evidence:
            raise ValueError("Цитата не совпадает с текстом по заданным смещениям")
        evidence = excerpt
    elif evidence:
        # Автоматические смещения только при ОДНОЗНАЧНОМ точном совпадении.
        first = text.find(evidence)
        if first >= 0 and text.find(evidence, first + 1) < 0:
            start_offset, end_offset = first, first + len(evidence)
    else:
        evidence = ""
    obj = QuestionSource(
        question_id=question_id, document_page_id=document_page_id,
        fragment_text=evidence, start_offset=start_offset, end_offset=end_offset,
    )
    session.add(obj)
    session.flush()
    return obj


def link_question_to_chunk(
    session: Session, *, question_id: int, chunk_id: int, evidence: str,
) -> QuestionSource:
    """Привязка B-вопроса к сохранённому чанку.

    Не подменяет цитату содержимым чанка и не придумывает координаты цитаты.
    Даже если цитата не подтвердилась, сохраняем её для ручного ревью.
    """
    question = _required(session, Question, question_id, "Вопрос")
    chunk = _required(session, DocumentChunk, chunk_id, "Чанк")
    if question.generation_run_id is not None and question.generation_run_id != chunk.generation_run_id:
        raise ValueError("Вопрос и чанк из разных запусков генерации")
    has_span = session.scalar(select(ChunkSpan.id).where(ChunkSpan.chunk_id == chunk_id).limit(1))
    if has_span is None:
        raise ValueError("У чанка нет сохранённых координат страниц")
    item = QuestionSource(question_id=question_id, chunk_id=chunk_id,
                          fragment_text=str(evidence or ""))
    session.add(item)
    session.flush()
    return item


def _write_topics_and_concepts(session: Session, run_id: int, question_set: Any,
                               chunk_ids: dict[str, int]) -> dict[str, int]:
    """Дополнительно сохраняем смысловые метаданные B, чтобы не терять связи."""
    topics_by_external: dict[str, int] = {}
    for topic in _get(question_set, "topics", []):
        ext = str(_get(topic, "id"))
        if ext in topics_by_external:
            raise ValueError(f"Повторяющийся ID темы: {ext}")
        row = GenerationTopic(
            generation_run_id=run_id, external_topic_id=ext,
            title=str(_get(topic, "title")), description=str(_get(topic, "description", "")),
            keywords=list(_get(topic, "keywords", [])), page_refs=list(_get(topic, "pages", [])),
        )
        session.add(row)
        session.flush()
        topics_by_external[ext] = row.id
        for chunk_ref in set(_get(topic, "chunk_ids", [])):
            if chunk_ref not in chunk_ids:
                raise ValueError(f"Неизвестный chunk_id {chunk_ref} у темы {ext}")
            session.add(TopicChunk(generation_run_id=run_id, topic_id=row.id,
                                   chunk_id=chunk_ids[chunk_ref]))
    for concept in _get(question_set, "concepts", []):
        row = GenerationConcept(
            generation_run_id=run_id, term=str(_get(concept, "term")),
            definition=str(_get(concept, "definition", "")),
            page_refs=list(_get(concept, "pages", [])),
        )
        session.add(row)
        session.flush()
        for chunk_ref in set(_get(concept, "chunk_ids", [])):
            if chunk_ref not in chunk_ids:
                raise ValueError(f"Неизвестный chunk_id {chunk_ref} у понятия")
            session.add(ConceptChunk(generation_run_id=run_id, concept_id=row.id,
                                     chunk_id=chunk_ids[chunk_ref]))
    session.flush()
    return topics_by_external


def import_analysis_result(
    session: Session, *, document_result: Any, storage_path: str,
    question_set: Any, chunks: Sequence[Any],
    config: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Атомарная передача результатов A+B в БД потока C.

    B QuestionSet не отдаёт список чанков: их НУЖНО передать отдельно.
    Важно получить chunks через chunk_document(document_result, config.chunking)
    с ТОЙ ЖЕ конфигурацией, что и analyze_document(...).

    Вызывающий код управляет COMMIT/ROLLBACK. Не включает LLM или обработку PDF.
    Возвращает IDs документа, запуска, вопросов и статус проверки цитат.
    """
    metadata = _get(question_set, "document", {})
    if _get(metadata, "file_name", None) != _get(document_result, "file_name"):
        raise ValueError("QuestionSet относится к другому имени документа")
    expected_pages = _get(metadata, "pages", None)
    if expected_pages is not None and expected_pages != len(_get(document_result, "pages")):
        raise ValueError("QuestionSet и DocumentResult имеют разное число страниц")

    doc = save_document_result(session, document_result=document_result, storage_path=storage_path)
    run = save_generation_run(session, document_id=doc.id,
                              result_meta=_get(question_set, "meta", {}), config=config)
    chunk_map = save_chunks(session, run_id=run.id, chunks=chunks)
    topic_map = _write_topics_and_concepts(session, run.id, question_set, chunk_map)

    new_ids: dict[str, int] = {}
    quote_statuses: dict[str, str] = {}
    for q in _get(question_set, "questions", []):
        ext_id = str(_get(q, "id"))
        if not ext_id.strip() or ext_id in new_ids:
            raise ValueError(f"Пустой/повторный ID вопроса: {ext_id}")
        q_type = _get(q, "type")
        if q_type not in _VALID_TYPES:
            raise ValueError(f"Неизвестный тип вопроса: {q_type}")
        ext_chunk = str(_get(q, "chunk_id"))
        if ext_chunk not in chunk_map:
            raise ValueError(f"Для вопроса {ext_id} не найден chunk_id={ext_chunk}")
        spans = list(_get(next(c for c in chunks if str(_get(c, "id")) == ext_chunk), "spans"))
        expected_refs = {int(_get(sp, "page_number")) for sp in spans}
        actual_refs = {int(n) for n in _get(q, "page_refs", [])}
        if expected_refs != actual_refs:
            raise ValueError(f"page_refs вопроса {ext_id} не совпадают с координатами чанка")
        topic_ref = _get(q, "topic_id", None)
        if topic_ref is not None and topic_ref not in topic_map:
            raise ValueError(f"Вопрос {ext_id} ссылается на отсутствующую тему")
        options = list(_get(q, "options", []))
        if q_type in {"single_choice", "multi_choice"} and len(options) < 2:
            raise ValueError(f"Для вопроса {ext_id} требуется >=2 варианта ответа")
        if q_type in {"scale", "open"} and options:
            raise ValueError(f"Вопрос {ext_id} не должен иметь вариантов ответа")
        scale = _get(q, "scale", None)
        if q_type == "scale" and (not isinstance(scale, Mapping) or not scale):
            raise ValueError(f"У вопроса {ext_id} нет настроек шкалы")
        if q_type != "scale" and scale is not None:
            raise ValueError(f"У вопроса {ext_id} тип не scale, но шкала задана")

        saved = Question(
            generation_run_id=run.id, external_question_id=ext_id,
            question_type_code=q_type, question_text=str(_get(q, "text")),
            origin="generated", review_status="draft", topic_id=topic_map.get(topic_ref),
            scale_config=dict(scale) if scale is not None else None,
            rubric=list(_get(q, "rubric", [])), scores=dict(_get(q, "scores", {})),
            issues=list(_get(q, "issues", [])), is_valid=bool(_get(q, "valid", True)),
        )
        session.add(saved)
        session.flush()
        for pos, option in enumerate(options, start=1):
            session.add(QuestionOption(
                question_id=saved.id, position=pos,
                external_option_id=str(_get(option, "id")),
                option_text=str(_get(option, "text")),
                is_correct=_get(option, "is_correct", None),
                verdict=_get(option, "verdict", None),
            ))
        evidence = str(_get(q, "evidence", "") or "")
        link_question_to_chunk(session, question_id=saved.id,
                               chunk_id=chunk_map[ext_chunk], evidence=evidence)
        new_ids[ext_id] = saved.id
        content = str(_get(next(c for c in chunks if str(_get(c, "id")) == ext_chunk), "text"))
        quote_statuses[ext_id] = evidence_status(evidence, content)

    from sqlalchemy import func
    run.status = "completed"
    run.finished_at = func.now()
    session.flush()
    return {"document_id": doc.id, "generation_run_id": run.id,
            "question_ids": new_ids, "citation_statuses": quote_statuses,
            "chunk_ids": chunk_map}


def get_question_sources(session: Session, *, question_id: int) -> list[dict[str, Any]]:
    """Данные для интерфейса ревью: файл, страницы, цитата, точные spans.

    'exact'/'normalized' — цитата обнаружена в указанном тексте.
    'partial'/'unverified'/'missing' — не подтверждена полностью.
    Координаты цитаты внутри chunk НЕ выдумываются: spans принадлежат chunk.
    """
    _required(session, Question, question_id, "Вопрос")
    rows = list(session.scalars(
        select(QuestionSource).where(QuestionSource.question_id == question_id)
        .order_by(QuestionSource.id)
    ))
    result: list[dict[str, Any]] = []
    for link in rows:
        if link.document_page_id is not None:
            page = _required(session, DocumentPage, link.document_page_id, "Страница")
            doc = _required(session, Document, page.document_id, "Документ")
            base = _page_text(page)
            status = evidence_status(link.fragment_text, base)
            if link.start_offset is not None:
                if base[link.start_offset:link.end_offset] != link.fragment_text:
                    status = "unverified"
            spans = [{
                "page_number": page.page_number,
                "start": link.start_offset,
                "end": link.end_offset,
                "excerpt": (base[link.start_offset:link.end_offset]
                            if link.start_offset is not None else None),
                "ocr_confidence": float(page.confidence) if page.confidence is not None else None,
                "text_source": page.source,
            }]
            kind, chunk_external_id, preview = "page", None, None
        else:
            chunk = _required(session, DocumentChunk, link.chunk_id, "Чанк")
            run = _required(session, GenerationRun, chunk.generation_run_id, "Запуск")
            doc = _required(session, Document, run.document_id, "Документ")
            span_rows = list(session.scalars(
                select(ChunkSpan).where(ChunkSpan.chunk_id == chunk.id)
                .order_by(ChunkSpan.span_order)
            ))
            spans = []
            for span in span_rows:
                page = _required(session, DocumentPage, span.document_page_id, "Страница")
                base = _page_text(page)
                spans.append({
                    "page_number": page.page_number,
                    "start": span.char_start, "end": span.char_end,
                    "excerpt": base[span.char_start:span.char_end],
                    "ocr_confidence": float(page.confidence) if page.confidence is not None else None,
                    "text_source": page.source,
                })
            status = evidence_status(link.fragment_text, chunk.chunk_text)
            kind, chunk_external_id, preview = "chunk", chunk.external_chunk_id, chunk.chunk_text
        result.append({
            "source_id": link.id,
            "question_id": link.question_id,
            "kind": kind,
            "document_id": doc.id,
            "file_name": doc.file_name,
            "storage_path": doc.storage_path,
            "external_chunk_id": chunk_external_id,
            "evidence": link.fragment_text,
            "evidence_status": status,
            "spans": spans,
            "chunk_text": preview,
        })
    return result


def unlink_question_source(session: Session, *, question_id: int, source_id: int) -> None:
    """Удаляет только ссылку; исходные документы, чанки и вопросы не меняет."""
    row = _required(session, QuestionSource, source_id, "Источник вопроса")
    if row.question_id != question_id:
        raise ValueError("Источник принадлежит другому вопросу")
    session.delete(row)
    session.flush()
