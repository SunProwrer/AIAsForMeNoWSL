"""Сверить ORM-модели с реально созданными таблицами в PostgreSQL.

Запуск из корня проекта: python -m src.db.verify_schema
Ничего не создаёт и не изменяет в БД.
"""

from sqlalchemy import inspect

from .connection import engine
from .models import Base


def verify() -> None:
    inspector = inspect(engine)
    actual_tables = set(inspector.get_table_names(schema='public'))
    expected_tables = set(Base.metadata.tables)

    discrepancies = []
    missing_tables = expected_tables - actual_tables
    if missing_tables:
        discrepancies.append('Отсутствуют таблицы: ' + ', '.join(sorted(missing_tables)))

    for table_name in sorted(expected_tables & actual_tables):
        expected = set(Base.metadata.tables[table_name].columns.keys())
        actual = {column['name'] for column in inspector.get_columns(table_name, schema='public')}
        missing_columns = expected - actual
        extra_columns = actual - expected
        if missing_columns:
            discrepancies.append(f'{table_name}: отсутствуют столбцы {sorted(missing_columns)}')
        if extra_columns:
            discrepancies.append(f'{table_name}: лишние столбцы {sorted(extra_columns)}')
        db_pk = set(inspector.get_pk_constraint(table_name, schema='public').get('constrained_columns') or [])
        orm_pk = {col.name for col in Base.metadata.tables[table_name].primary_key.columns}
        if db_pk != orm_pk:
            discrepancies.append(f'{table_name}: PK БД {sorted(db_pk)} != ORM {sorted(orm_pk)}')

    extra_tables = actual_tables - expected_tables
    if extra_tables:
        print('Дополнительные таблицы в public:', ', '.join(sorted(extra_tables)))

    if discrepancies:
        for issue in discrepancies:
            print('ОШИБКА:', issue)
        raise SystemExit(1)

    print(f'OK: все {len(expected_tables)} таблиц, столбцы и первичные ключи ORM совпадают с PostgreSQL')
    print('Проверка внешних ключей, CHECK и триггеров — за PostgreSQL; здесь они не сверяются.')


if __name__ == '__main__':
    verify()
