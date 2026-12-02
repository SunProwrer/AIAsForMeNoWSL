"""Оффлайн-проверка ORM-схемы; сервер PostgreSQL не нужен."""

from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import configure_mappers

from src.db.models import Base, Question, QuestionOption, Survey, SurveySection


def test_18_tables_mapped():
    assert len(Base.metadata.tables) == 18
    assert {'questions', 'surveys', 'generation_runs', 'document_chunks'} <= set(Base.metadata.tables)


def test_all_mappers_configure():
    configure_mappers()
    assert inspect(Question).local_table.name == 'questions'
    assert inspect(Survey).local_table.name == 'surveys'


def test_sample_inserts_compile_as_postgresql():
    dialect = postgresql.dialect()
    for mapped_cls in [Question, QuestionOption, Survey, SurveySection]:
        sql = str(mapped_cls.__table__.insert().compile(dialect=dialect))
        assert mapped_cls.__tablename__ in sql


def test_manual_question_fields_and_foreign_key():
    q = Base.metadata.tables['questions']
    assert {'id','question_type_code','question_text','origin','review_status'} <= set(q.columns.keys())
    assert any(fk.target_fullname == 'question_types.code' for fk in q.c.question_type_code.foreign_keys)
    assert Base.metadata.tables['survey_questions'].c.question_id.foreign_keys
