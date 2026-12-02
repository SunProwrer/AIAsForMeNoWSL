"""Демонстрация задачи #23: создать вопросы в транзакции, экспортировать и откатить.

Из корня проекта:
    python3 -m src.db.demo_export_survey --out exports/demo_survey.txt

TXT сохраняется на диске; тестовые записи из PostgreSQL всегда откатываются.
"""

import argparse
from pathlib import Path

from .connection import SessionLocal
from .repositories import questions, surveys
from .services import survey_builder
from .services.survey_export import export_survey_to_txt


def run(output_path: str | Path, *, overwrite: bool = False) -> Path:
    with SessionLocal() as db:
        try:
            q1 = questions.create_manual_question(
                db, text='Покупали ли вы наш продукт?',
                question_type_code='single_choice', options=['Да', 'Нет'],
            )
            q2 = questions.create_manual_question(
                db, text='Почему вы ещё не покупали наш продукт?',
                question_type_code='open',
            )
            q3 = questions.create_manual_question(
                db, text='Оцените удобство покупки',
                question_type_code='scale',
                scale_config={
                    'min': 1, 'max': 5,
                    'labels': {'1': 'Очень неудобно', '5': 'Очень удобно'},
                },
            )
            q4 = questions.create_manual_question(
                db, text='Какие способы покупки вы предпочитаете?',
                question_type_code='multi_choice',
                options=['Онлайн', 'Магазин', 'По телефону'],
            )
            survey = surveys.create_survey(
                db, title='Исследование клиентского опыта',
                description='Анкета для изучения покупательского поведения.',
            )
            intro = surveys.create_section(db, survey_id=survey.id, title='Опыт покупок')
            scores = surveys.create_section(db, survey_id=survey.id, title='Оценка и предпочтения')
            p1 = surveys.add_question_to_section(db, section_id=intro.id, question_id=q1.id)
            surveys.add_question_to_section(db, section_id=intro.id, question_id=q2.id)
            p3 = surveys.add_question_to_section(db, section_id=scores.id, question_id=q3.id)
            surveys.add_question_to_section(db, section_id=scores.id, question_id=q4.id)
            yes = questions.list_options(db, q1.id)[0]
            survey_builder.add_or_update_branch(
                db, from_placement_id=p1.id, option_id=yes.id,
                to_placement_id=p3.id,
            )

            path = export_survey_to_txt(db, survey.id, output_path, overwrite=overwrite)
            print(f'TXT экспортирован: {path.resolve()}')
            print('Демонстрационные записи будут отменены: ROLLBACK')
            return path
        finally:
            db.rollback()


def main() -> None:
    parser = argparse.ArgumentParser(description='Демонстрация экспорта опроса в TXT')
    parser.add_argument('--out', default='exports/demo_survey.txt', help='Путь к выходному TXT')
    parser.add_argument('--overwrite', action='store_true', help='Перезаписать существующий TXT')
    args = parser.parse_args()
    run(args.out, overwrite=args.overwrite)


if __name__ == '__main__':
    main()
