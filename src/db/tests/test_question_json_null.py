"""Регрессионный тест: scale_config=None должен храниться как SQL NULL.

Запуск из корня проекта: python3 -m pytest -q tests/test_question_json_null.py
"""

from sqlalchemy.dialects import postgresql
from src.db.models import Question


def test_question_scale_config_python_none_is_sql_null():
    col = Question.__table__.c.scale_config
    assert col.nullable is True
    assert col.type.none_as_null is True
    processor = col.type.bind_processor(postgresql.dialect())
    assert processor(None) is None
    assert processor({"min": 1, "max": 5}) is not None
