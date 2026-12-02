"""SQLAlchemy 2.x ORM-модели для УЖЕ СОЗДАННОЙ PostgreSQL-схемы v2.

Источник истины: schema_postgresql_v2.sql (18 таблиц).
ВАЖНО: файл НЕ вызывает metadata.create_all(), не изменяет структуру БД.
Ограничения CHECK, триггеры и индексы существуют в PostgreSQL и остаются действовать.
"""

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger, Boolean, DateTime, ForeignKey, ForeignKeyConstraint,
    Identity, Integer, Numeric, PrimaryKeyConstraint, String, Text,
    UniqueConstraint, text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Document(Base):
    __tablename__ = 'documents'

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    file_name: Mapped[str] = mapped_column(Text, nullable=False)
    storage_path: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    processing_status: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'uploaded'"))
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text('now()'))


class DocumentPage(Base):
    __tablename__ = 'document_pages'
    __table_args__ = (UniqueConstraint('document_id', 'page_number', name='uq_document_page'),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    document_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('documents.id', ondelete='CASCADE'), nullable=False)
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    page_text: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    raw_text: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    char_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text('0'))
    processing_status: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'completed'"))
    processing_error: Mapped[str | None] = mapped_column(Text)


class GenerationRun(Base):
    __tablename__ = 'generation_runs'

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    document_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('documents.id', ondelete='RESTRICT'), nullable=False)
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    language: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'ru'"))
    model_name: Mapped[str | None] = mapped_column(Text)
    prompt_version: Mapped[str | None] = mapped_column(Text)
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    result_meta: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'pending'"))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text('now()'))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_message: Mapped[str | None] = mapped_column(Text)


class DocumentChunk(Base):
    __tablename__ = 'document_chunks'
    __table_args__ = (
        UniqueConstraint('generation_run_id', 'external_chunk_id', name='uq_run_chunk'),
        UniqueConstraint('id', 'generation_run_id', name='uq_chunk_run_pair'),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    generation_run_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('generation_runs.id', ondelete='CASCADE'), nullable=False)
    external_chunk_id: Mapped[str] = mapped_column(String(64), nullable=False)
    chunk_text: Mapped[str] = mapped_column(Text, nullable=False)
    ocr_confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))


class ChunkSpan(Base):
    __tablename__ = 'chunk_spans'
    __table_args__ = (UniqueConstraint('chunk_id', 'span_order', name='uq_chunk_span_order'),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    chunk_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('document_chunks.id', ondelete='CASCADE'), nullable=False)
    document_page_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('document_pages.id', ondelete='RESTRICT'), nullable=False)
    span_order: Mapped[int] = mapped_column(Integer, nullable=False)
    char_start: Mapped[int] = mapped_column(Integer, nullable=False)
    char_end: Mapped[int] = mapped_column(Integer, nullable=False)


class GenerationTopic(Base):
    __tablename__ = 'generation_topics'
    __table_args__ = (
        UniqueConstraint('generation_run_id', 'external_topic_id', name='uq_run_topic'),
        UniqueConstraint('id', 'generation_run_id', name='uq_topic_run_pair'),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    generation_run_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('generation_runs.id', ondelete='CASCADE'), nullable=False)
    external_topic_id: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    keywords: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, server_default=text("'{}'::text[]"))
    page_refs: Mapped[list[int]] = mapped_column(ARRAY(Integer), nullable=False, server_default=text("'{}'::integer[]"))


class TopicChunk(Base):
    __tablename__ = 'topic_chunks'
    __table_args__ = (
        PrimaryKeyConstraint('topic_id', 'chunk_id'),
        ForeignKeyConstraint(['topic_id', 'generation_run_id'], ['generation_topics.id', 'generation_topics.generation_run_id'], ondelete='CASCADE'),
        ForeignKeyConstraint(['chunk_id', 'generation_run_id'], ['document_chunks.id', 'document_chunks.generation_run_id'], ondelete='CASCADE'),
    )

    generation_run_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    topic_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    chunk_id: Mapped[int] = mapped_column(BigInteger, nullable=False)


class GenerationConcept(Base):
    __tablename__ = 'generation_concepts'
    __table_args__ = (
        UniqueConstraint('generation_run_id', 'term', name='uq_run_concept'),
        UniqueConstraint('id', 'generation_run_id', name='uq_concept_run_pair'),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    generation_run_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('generation_runs.id', ondelete='CASCADE'), nullable=False)
    term: Mapped[str] = mapped_column(Text, nullable=False)
    definition: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    page_refs: Mapped[list[int]] = mapped_column(ARRAY(Integer), nullable=False, server_default=text("'{}'::integer[]"))


class ConceptChunk(Base):
    __tablename__ = 'concept_chunks'
    __table_args__ = (
        PrimaryKeyConstraint('concept_id', 'chunk_id'),
        ForeignKeyConstraint(['concept_id', 'generation_run_id'], ['generation_concepts.id', 'generation_concepts.generation_run_id'], ondelete='CASCADE'),
        ForeignKeyConstraint(['chunk_id', 'generation_run_id'], ['document_chunks.id', 'document_chunks.generation_run_id'], ondelete='CASCADE'),
    )

    generation_run_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    concept_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    chunk_id: Mapped[int] = mapped_column(BigInteger, nullable=False)


class QuestionType(Base):
    __tablename__ = 'question_types'

    code: Mapped[str] = mapped_column(String(32), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    requires_options: Mapped[bool] = mapped_column(Boolean, nullable=False)


class Question(Base):
    __tablename__ = 'questions'
    __table_args__ = (UniqueConstraint('generation_run_id', 'external_question_id', name='uq_run_external_question'),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    generation_run_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey('generation_runs.id', ondelete='RESTRICT'))
    external_question_id: Mapped[str | None] = mapped_column(String(64))
    question_type_code: Mapped[str] = mapped_column(String(32), ForeignKey('question_types.code'), nullable=False)
    question_text: Mapped[str] = mapped_column(Text, nullable=False)
    origin: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'manual'"))
    review_status: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'draft'"))
    topic_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey('generation_topics.id', ondelete='SET NULL'))
    scale_config: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    rubric: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    scores: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    issues: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    is_valid: Mapped[bool | None] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text('now()'))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text('now()'))


class QuestionOption(Base):
    __tablename__ = 'question_options'
    __table_args__ = (
        UniqueConstraint('question_id', 'position', name='uq_option_position', deferrable=True, initially='IMMEDIATE'),
        UniqueConstraint('question_id', 'external_option_id', name='uq_option_external'),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    question_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('questions.id', ondelete='CASCADE'), nullable=False)
    external_option_id: Mapped[str | None] = mapped_column(String(64))
    option_text: Mapped[str] = mapped_column(Text, nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    is_correct: Mapped[bool | None] = mapped_column(Boolean)
    verdict: Mapped[str | None] = mapped_column(String(16))


class QuestionSource(Base):
    __tablename__ = 'question_sources'

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    question_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('questions.id', ondelete='CASCADE'), nullable=False)
    chunk_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey('document_chunks.id', ondelete='RESTRICT'))
    document_page_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey('document_pages.id', ondelete='RESTRICT'))
    fragment_text: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    start_offset: Mapped[int | None] = mapped_column(Integer)
    end_offset: Mapped[int | None] = mapped_column(Integer)


class Survey(Base):
    __tablename__ = 'surveys'

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'draft'"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text('now()'))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text('now()'))


class SurveyDocument(Base):
    __tablename__ = 'survey_documents'
    __table_args__ = (PrimaryKeyConstraint('survey_id', 'document_id'),)

    survey_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('surveys.id', ondelete='CASCADE'), nullable=False)
    document_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('documents.id', ondelete='RESTRICT'), nullable=False)
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text('now()'))


class SurveySection(Base):
    __tablename__ = 'survey_sections'
    __table_args__ = (UniqueConstraint('survey_id', 'position', name='uq_survey_section_position', deferrable=True, initially='IMMEDIATE'),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    survey_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('surveys.id', ondelete='CASCADE'), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    position: Mapped[int] = mapped_column(Integer, nullable=False)


class SurveyQuestion(Base):
    __tablename__ = 'survey_questions'
    __table_args__ = (UniqueConstraint('section_id', 'position', name='uq_survey_question_position', deferrable=True, initially='IMMEDIATE'),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    section_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('survey_sections.id', ondelete='CASCADE'), nullable=False)
    question_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('questions.id', ondelete='RESTRICT'), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    is_required: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text('true'))


class SurveyLogicRule(Base):
    __tablename__ = 'survey_logic_rules'
    __table_args__ = (UniqueConstraint('from_survey_question_id', 'option_id', name='uq_transition_for_answer'),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    from_survey_question_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('survey_questions.id', ondelete='CASCADE'), nullable=False)
    option_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('question_options.id', ondelete='RESTRICT'), nullable=False)
    to_survey_question_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('survey_questions.id', ondelete='CASCADE'), nullable=False)
