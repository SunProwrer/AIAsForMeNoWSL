"""CLI для экспорта уже сохранённого опросника в TXT.

Из корня проекта:
    python3 -m src.db.export_survey --survey-id 1 --out exports/survey_1.txt
"""

import argparse

from .connection import SessionLocal
from .services.survey_export import export_survey_to_txt


def main() -> None:
    parser = argparse.ArgumentParser(description='Экспорт готового опросника в TXT (задача #23)')
    parser.add_argument('--survey-id', type=int, required=True, help='ID опроса из surveys')
    parser.add_argument('--out', required=True, help='Путь к выходному файлу .txt')
    parser.add_argument('--overwrite', action='store_true', help='Разрешить замену существующего файла')
    parser.add_argument('--no-logic', action='store_true', help='Не включать подсказки об условных переходах')
    args = parser.parse_args()

    with SessionLocal() as db:
        path = export_survey_to_txt(
            db,
            survey_id=args.survey_id,
            output_path=args.out,
            include_logic=not args.no_logic,
            overwrite=args.overwrite,
        )
    print(f'Опрос экспортирован: {path.resolve()}')


if __name__ == '__main__':
    main()
