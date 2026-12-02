"""Интеграционные тесты для уже работающей БД v2.

Запуск из корня проекта:
RUN_DB_TESTS=1 python3 -m pytest -q tests/test_survey_builder_integration.py

Тесты используют транзакцию и всегда откатывают тестовые данные.
"""

import os

import pytest

from src.db.repositories import questions, surveys
from src.db.services import survey_builder as builder

pytestmark = pytest.mark.skipif(
    os.getenv('RUN_DB_TESTS') != '1',
    reason='Интеграционные тесты включаются через RUN_DB_TESTS=1',
)


def test_builder_order_move_branch_and_cleanup():
    from src.db.connection import SessionLocal

    with SessionLocal() as db:
        try:
            q1 = questions.create_manual_question(
                db, text='Вопрос 1: покупали ли вы продукт?',
                question_type_code='single_choice', options=['Да', 'Нет'],
            )
            q2 = questions.create_manual_question(db, text='Вопрос 2: почему?', question_type_code='open')
            q3 = questions.create_manual_question(db, text='Вопрос 3: впечатления?', question_type_code='open')
            q4 = questions.create_manual_question(db, text='Вопрос 4: что улучшить?', question_type_code='open')
            survey = surveys.create_survey(db, title='Тест задачи 21')
            a = surveys.create_section(db, survey_id=survey.id, title='A')
            b = surveys.create_section(db, survey_id=survey.id, title='B')
            c = surveys.create_section(db, survey_id=survey.id, title='C')
            p1 = surveys.add_question_to_section(db, section_id=a.id, question_id=q1.id)
            p2 = surveys.add_question_to_section(db, section_id=a.id, question_id=q2.id)
            p3 = surveys.add_question_to_section(db, section_id=b.id, question_id=q3.id)
            p4 = surveys.add_question_to_section(db, section_id=b.id, question_id=q4.id)

            builder.reorder_sections(db, survey.id, [b.id, a.id, c.id])
            assert [x.id for x in surveys.list_sections(db, survey.id)] == [b.id, a.id, c.id]
            builder.reorder_sections(db, survey.id, [a.id, b.id, c.id])
            builder.reorder_questions(db, a.id, [p2.id, p1.id])
            assert [(x.id, x.position) for x in surveys.list_section_questions(db, a.id)] == [(p2.id, 1), (p1.id, 2)]
            builder.reorder_questions(db, a.id, [p1.id, p2.id])

            builder.move_question(db, p3.id, a.id, position=2)
            assert [(x.id, x.position) for x in surveys.list_section_questions(db, a.id)] == [
                (p1.id, 1), (p3.id, 2), (p2.id, 3),
            ]
            assert [(x.id, x.position) for x in surveys.list_section_questions(db, b.id)] == [(p4.id, 1)]

            opt_yes = questions.list_options(db, q1.id)[0]
            rule = builder.add_or_update_branch(
                db, from_placement_id=p1.id, option_id=opt_yes.id, to_placement_id=p2.id,
            )
            assert rule.id is not None
            assert builder.get_first_question(db, survey.id).id == p1.id
            assert builder.next_question(db, current_placement_id=p1.id).id == p3.id
            assert builder.next_question(db, current_placement_id=p1.id, selected_option_id=opt_yes.id).id == p2.id

            # При возврате назад через перестановку сервис сообщает об ошибке.
            # Транзакция savepoint откатывает неудачную попытку перестановки.
            with pytest.raises(ValueError, match='обратный переход'):
                with db.begin_nested():
                    builder.reorder_questions(db, a.id, [p2.id, p1.id, p3.id])
            assert [x.id for x in surveys.list_section_questions(db, a.id)] == [p1.id, p3.id, p2.id]
            with pytest.raises(ValueError, match='последующему'):
                builder.add_or_update_branch(
                    db, from_placement_id=p1.id, option_id=opt_yes.id, to_placement_id=p1.id,
                )

            snapshot = builder.get_survey_structure(db, survey.id)
            assert snapshot['title'] == 'Тест задачи 21'
            assert [s['position'] for s in snapshot['sections']] == [1, 2, 3]
            assert snapshot['sections'][0]['questions'][0]['placement_id'] == p1.id
            assert snapshot['sections'][0]['questions'][0]['branches'][0]['to_placement_id'] == p2.id

            # При удалении цели перехода правило каскадно удалится, сам вопрос останется.
            builder.remove_placement(db, p2.id)
            assert questions.get_question(db, q2.id) is not None
            assert builder.next_question(db, current_placement_id=p1.id, selected_option_id=opt_yes.id).id == p3.id
            assert [(x.id, x.position) for x in surveys.list_section_questions(db, a.id)] == [
                (p1.id, 1), (p3.id, 2),
            ]

            builder.remove_section(db, b.id)
            assert [(x.id, x.position) for x in surveys.list_sections(db, survey.id)] == [
                (a.id, 1), (c.id, 2),
            ]
            assert builder.next_question(db, current_placement_id=p3.id) is None
        finally:
            db.rollback()


def test_reject_cross_survey_move_and_duplicate_order():
    from src.db.connection import SessionLocal

    with SessionLocal() as db:
        try:
            q = questions.create_manual_question(db, text='Вопрос для теста перемещения', question_type_code='open')
            one = surveys.create_survey(db, title='Первый опрос')
            two = surveys.create_survey(db, title='Второй опрос')
            a = surveys.create_section(db, survey_id=one.id, title='A')
            b = surveys.create_section(db, survey_id=two.id, title='B')
            p = surveys.add_question_to_section(db, section_id=a.id, question_id=q.id)
            with pytest.raises(ValueError, match='другого опроса'):
                builder.move_question(db, p.id, b.id, 1)
            with pytest.raises(ValueError, match='все существующие ID'):
                builder.reorder_sections(db, one.id, [a.id, a.id])
            assert surveys.list_section_questions(db, a.id)[0].id == p.id
        finally:
            db.rollback()
