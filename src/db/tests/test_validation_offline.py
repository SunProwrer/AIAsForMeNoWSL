"""Проверки бизнес-валидации без БД."""

from unittest.mock import Mock
import pytest

from src.db.models import QuestionType
from src.db.repositories.questions import create_manual_question
from src.db.repositories.surveys import create_survey


def _fake_db() -> Mock:
    db = Mock()
    db.get.return_value = QuestionType(code='single_choice', display_name='Выбор', requires_options=True)
    return db


def test_manual_question_rejects_empty_text():
    with pytest.raises(ValueError, match='пустым'):
        create_manual_question(_fake_db(), text=' ', question_type_code='single_choice', options=['Да', 'Нет'])


def test_choice_question_rejects_single_option():
    with pytest.raises(ValueError, match='хотя бы два'):
        create_manual_question(_fake_db(), text='Текст', question_type_code='single_choice', options=['Да'])


def test_invalid_question_type_is_rejected():
    db = _fake_db()
    db.get.return_value = None
    with pytest.raises(ValueError, match='Неизвестный тип'):
        create_manual_question(db, text='Текст', question_type_code='nonexistent', options=[])


def test_survey_rejects_empty_title():
    with pytest.raises(ValueError, match='пустым'):
        create_survey(Mock(), title='   ')
