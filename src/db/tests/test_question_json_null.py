from sqlalchemy.dialects import postgresql
from src.db.models import Question


def test_question_scale_config_python_none_is_sql_null():
    col = Question.__table__.c.scale_config
    assert col.nullable is True
    assert col.type.none_as_null is True
    dialect = postgresql.dialect()
    processor = col.type.dialect_impl(dialect).bind_processor(dialect)
    assert processor is not None
    assert processor(None) is None
    assert processor({"min": 1, "max": 5}) is not None
