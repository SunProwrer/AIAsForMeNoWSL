"""Демонстрация сборки опроса (задача #21).

Запуск: python3 -m src.db.demo_survey_builder
По умолчанию ROLLBACK; --commit сохраняет пример в БД.
"""

import argparse
import json

from .connection import SessionLocal
from .repositories import questions, surveys
from .services import survey_builder as builder


def run(persist: bool = False) -> None:
    with SessionLocal() as db:
        try:
            q1 = questions.create_manual_question(
                db, text='Покупали ли вы наш продукт за последний месяц?',
                question_type_code='single_choice', options=['Да', 'Нет'],
            )
            q2 = questions.create_manual_question(
                db, text='Какие факторы влияют на ваш выбор?',
                question_type_code='open',
            )
            q3 = questions.create_manual_question(
                db, text='Как вы оцениваете качество обслуживания?',
                question_type_code='scale',
                scale_config={'min': 1, 'max': 5, 'min_label': 'Плохо', 'max_label': 'Отлично'},
            )
            survey = surveys.create_survey(db, title='Демонстрация задачи №21')
            shopping = surveys.create_section(db, survey_id=survey.id, title='Покупки')
            service = surveys.create_section(db, survey_id=survey.id, title='Сервис')
            p1 = surveys.add_question_to_section(db, section_id=shopping.id, question_id=q1.id)
            p2 = surveys.add_question_to_section(db, section_id=shopping.id, question_id=q2.id)
            p3 = surveys.add_question_to_section(db, section_id=service.id, question_id=q3.id)

            print('Исходные секции:', [x.title for x in surveys.list_sections(db, survey.id)])
            builder.reorder_sections(db, survey.id, [service.id, shopping.id])
            builder.reorder_sections(db, survey.id, [shopping.id, service.id])
            print('Секции после перестановки:', [x.title for x in surveys.list_sections(db, survey.id)])

            builder.move_question(db, p3.id, shopping.id, position=2)
            print('После переноса в «Покупки»:',
                  [x.id for x in surveys.list_section_questions(db, shopping.id)])
            builder.reorder_questions(db, shopping.id, [p1.id, p2.id, p3.id])
            builder.remove_section(db, service.id)

            option_yes = questions.list_options(db, q1.id)[0]
            rule = builder.add_or_update_branch(
                db, from_placement_id=p1.id, option_id=option_yes.id,
                to_placement_id=p3.id,
            )
            print('Правило перехода:', rule.id)
            print('После ответа «Да»:', builder.next_question(
                db, current_placement_id=p1.id, selected_option_id=option_yes.id,
            ).id)
            print('Без правила (обычный порядок):',
                  builder.next_question(db, current_placement_id=p1.id).id)

            snapshot = builder.get_survey_structure(db, survey.id)
            print('Итоговая структура опросника:')
            print(json.dumps(snapshot, ensure_ascii=False, indent=2))

            if persist:
                db.commit()
                print('COMMIT: демонстрационный опрос и вопросы сохранены в БД')
            else:
                db.rollback()
                print('ROLLBACK: изменения не сохранены')
        except Exception:
            db.rollback()
            raise


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Демонстрация сборки опросника (#21)')
    parser.add_argument('--commit', action='store_true', help='Сохранить демонстрационные записи')
    args = parser.parse_args()
    run(persist=args.commit)
