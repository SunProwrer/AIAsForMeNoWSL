"""Интеграционный тест задачи #23 на текущей PostgreSQL (ROLLBACK)."""

import os
import pytest

from src.db.repositories import questions, surveys
from src.db.services.survey_builder import add_or_update_branch
from src.db.services.survey_export import export_survey_to_txt

pytestmark = pytest.mark.skipif(
    os.getenv('RUN_DB_TESTS') != '1',
    reason='Интеграционные тесты включаются через RUN_DB_TESTS=1',
)


def test_export_from_postgres_and_rollback(tmp_path):
    from src.db.connection import SessionLocal

    with SessionLocal() as db:
        try:
            q1 = questions.create_manual_question(
                db, text='Пробовали ли вы приложение?',
                question_type_code='single_choice', options=['Да', 'Нет'],
            )
            q2 = questions.create_manual_question(
                db, text='Чего не хватает?', question_type_code='open',
            )
            q3 = questions.create_manual_question(
                db, text='Оцените скорость', question_type_code='scale',
                scale_config={'min': 1, 'max': 5, 'labels': {'1': 'Медленно', '5': 'Быстро'}},
            )
            survey = surveys.create_survey(db, title='Тест экспорта')
            s1 = surveys.create_section(db, survey_id=survey.id, title='Основное')
            s2 = surveys.create_section(db, survey_id=survey.id, title='Оценка')
            p1 = surveys.add_question_to_section(db, section_id=s1.id, question_id=q1.id)
            surveys.add_question_to_section(db, section_id=s1.id, question_id=q2.id)
            p3 = surveys.add_question_to_section(db, section_id=s2.id, question_id=q3.id)
            yes = questions.list_options(db, q1.id)[0]
            add_or_update_branch(db, from_placement_id=p1.id, option_id=yes.id, to_placement_id=p3.id)
            path = tmp_path / 'опрос.txt'
            result = export_survey_to_txt(db, survey.id, path)
            assert result == path
            text = path.read_text(encoding='utf-8')
            assert '1. Пробовали ли вы приложение?' in text
            assert '2. Чего не хватает?' in text
            assert '3. Оцените скорость' in text
            assert 'Если «Да» — перейти к вопросу №3' in text
            assert 'Шкала: от 1 до 5' in text
            assert '1 — Медленно' in text
            with pytest.raises(FileExistsError):
                export_survey_to_txt(db, survey.id, path)
        finally:
            db.rollback()
