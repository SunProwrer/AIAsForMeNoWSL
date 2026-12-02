"""Unit-тесты работы с порядком без подключения к PostgreSQL."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.db.services.survey_builder import _insert_at, _renumber, _validate_order


def test_reorder_ids_exactly_once():
    _validate_order([1, 2, 3], [3, 1, 2])
    with pytest.raises(ValueError, match='все существующие ID'):
        _validate_order([1, 2, 3], [1, 1, 3])
    with pytest.raises(ValueError, match='все существующие ID'):
        _validate_order([1, 2, 3], [1, 2])
    with pytest.raises(ValueError, match='все существующие ID'):
        _validate_order([1, 2, 3], [1, 2, 4])


def test_position_is_one_based_after_move():
    assert _insert_at([10, 20, 30], 10, 3) == [20, 30, 10]
    assert _insert_at([10, 20, 30], 30, 1) == [30, 10, 20]
    with pytest.raises(ValueError, match='Позиция'):
        _insert_at([10, 20, 30], 20, 0)
    with pytest.raises(ValueError, match='Перемещаемого'):
        _insert_at([10, 20, 30], 99, 1)


def test_renumber_two_phase_avoids_existing_positions():
    session = Mock()
    a = SimpleNamespace(id=1, position=1)
    b = SimpleNamespace(id=2, position=2)
    c = SimpleNamespace(id=3, position=5)
    snapshots = []
    session.flush.side_effect = lambda: snapshots.append([a.position, b.position, c.position])

    _renumber(session, [a, b, c], [c.id, a.id, b.id])
    assert snapshots[0] == [6, 7, 8]  # Все временные значения вне существующего диапазона
    assert snapshots[1] == [2, 3, 1]
    assert session.flush.call_count == 2
