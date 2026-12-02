"""Интеграционный тест (ТОЛЬКО при RUN_DB_TESTS=1).

Вся запись выполняется в одной транзакции и в конце откатывается.
Запуск из корня: RUN_DB_TESTS=1 python -m pytest -q tests/test_db_integration.py
"""

import os
import pytest

from src.db.repositories import questions, surveys


@pytest.mark.skipif(os.getenv('RUN_DB_TESTS') != '1', reason='Задайте RUN_DB_TESTS=1 для теста PostgreSQL')
def test_create_read_update_delete_and_survey_in_postgres():
    from src.db.connection import SessionLocal

    with SessionLocal() as db:
        try:
            q = questions.create_manual_question(
                db, text='Тестовый вопрос для CRUD?', question_type_code='single_choice',
                options=['Да', 'Нет'],
            )
            assert q.id is not None
            assert len(questions.list_options(db, q.id)) == 2
            questions.update_question(db, q.id, text='Новый текст вопроса?', review_status='approved')
            assert questions.get_question(db, q.id).review_status == 'approved'

            s = surveys.create_survey(db, title='Тестовый опрос CRUD')
            sec = surveys.create_section(db, survey_id=s.id, title='Раздел')
            item = surveys.add_question_to_section(db, section_id=sec.id, question_id=q.id)
            assert surveys.list_section_questions(db, sec.id)[0].question_id == q.id

            with pytest.raises(ValueError, match='используется'):
                questions.delete_question(db, q.id)

            surveys.remove_question_from_section(db, item.id)
            questions.delete_question(db, q.id)
            assert questions.get_question(db, q.id) is None
            surveys.delete_survey(db, s.id)
            assert surveys.get_survey(db, s.id) is None
        finally:
            db.rollback()
