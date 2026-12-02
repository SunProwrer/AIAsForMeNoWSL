"""Безопасное демонстрационное использование CRUD.

По умолчанию ROLLBACK: оставляет БД без изменений.
С --commit тестовые записи сохраняются: python -m src.db.demo_crud --commit
"""

import argparse

from .connection import SessionLocal
from .repositories import questions, surveys


def run(persist: bool = False) -> None:
    with SessionLocal() as db:
        try:
            q = questions.create_manual_question(
                db,
                text='Как вы оцениваете качество обслуживания?',
                question_type_code='single_choice',
                options=['Отлично', 'Хорошо', 'Удовлетворительно', 'Плохо'],
            )
            print('Создан вопрос:', q.id, q.question_text)
            print('Вариантов:', len(questions.list_options(db, q.id)))

            questions.update_question(db, q.id, review_status='approved')
            print('Новый статус вопроса:', questions.get_question(db, q.id).review_status)

            survey = surveys.create_survey(db, title='Демонстрационный опрос', description='Проверка CRUD')
            section = surveys.create_section(db, survey_id=survey.id, title='Общие вопросы')
            item = surveys.add_question_to_section(db, section_id=section.id, question_id=q.id)
            print(f'Создан опрос #{survey.id}, секция #{section.id}, включение вопроса #{item.id}')
            print('Вопросов в секции:', len(surveys.list_section_questions(db, section.id)))

            # Проверка удаления включения, не самого вопроса
            surveys.remove_question_from_section(db, item.id)
            print('После удаления включения вопрос сохранился:', questions.get_question(db, q.id) is not None)

            if persist:
                db.commit()
                print('COMMIT: вопрос, опрос и секция сохранены в БД')
            else:
                db.rollback()
                print('ROLLBACK: БД осталась без изменений')
        except Exception:
            db.rollback()
            raise


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Демонстрация CRUD в PostgreSQL')
    parser.add_argument('--commit', action='store_true', help='Сохранить тестовые записи в БД')
    args = parser.parse_args()
    run(persist=args.commit)
