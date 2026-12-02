"""Быстрые тесты привязки — без PostgreSQL и вызовов LLM."""

import pytest
from src.db.services.source_links import evidence_status, _normalize


@pytest.mark.parametrize("evidence,content,expected", [
    ("Цена влияет на выбор", "Цена влияет на выбор товара.", "exact"),
    ("Цена влияет на выбор товара", "ЦЕНА   влияет на выбор, товара.", "normalized"),
    ("Совсем другой текст", "Цена влияет на выбор товара.", "unverified"),
    ("", "Цена влияет на выбор товара.", "missing"),
    ("  ", "Цена влияет на выбор товара.", "missing"),
    ("Длинная цитата", "", "unverified"),
])
def test_evidence_status(evidence, content, expected):
    assert evidence_status(evidence, content) == expected


def test_partial_quote_not_treated_as_verified():
    prefix = "Этот исследовательский отчёт содержит наблюдения о предпочтениях покупателей и их поведении "
    assert len(_normalize(prefix)) > 80
    status = evidence_status(prefix + "НЕСУЩЕСТВУЮЩЕЕ ПРОДОЛЖЕНИЕ", prefix + "на этой странице")
    assert status == "partial"
    assert status not in {"exact", "normalized"}


def test_quote_compares_words_not_case_or_punctuation():
    assert evidence_status("ПОКУПАТЕЛИ ОЦЕНИВАЮТ КАЧЕСТВО", "Покупатели оценивают качество!") == "normalized"


def test_no_confirmation_of_short_substring_not_present():
    assert evidence_status("Нет подтверждения", "Во всём документе другое содержание") == "unverified"
