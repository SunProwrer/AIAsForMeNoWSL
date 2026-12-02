"""Тесты только форматирования TXT: PostgreSQL не требуется."""

import pytest
from src.db.services.survey_export import render_survey_text, _atomic_write


def snapshot():
    return {
        'id': 42, 'title': 'Опрос покупателей',
        'description': 'Просим ответить на несколько вопросов.', 'status': 'draft',
        'sections': [
            {
                'id': 2, 'title': 'Удовлетворённость', 'description': '', 'position': 2,
                'questions': [
                    {
                        'placement_id': 302, 'question_id': 22,
                        'position': 1, 'text': 'Удобен ли сервис?', 'type': 'scale',
                        'is_required': True, 'options': [], 'branches': [],
                    },
                    {
                        'placement_id': 303, 'question_id': 23,
                        'position': 2, 'text': 'Что стоит улучшить?', 'type': 'open',
                        'is_required': False, 'options': [], 'branches': [],
                    },
                ],
            },
            {
                'id': 1, 'title': 'Покупки', 'description': 'Первый раздел', 'position': 1,
                'questions': [
                    {
                        'placement_id': 301, 'question_id': 21, 'position': 1,
                        'text': 'Покупали ли вы продукт?', 'type': 'single_choice',
                        'is_required': True,
                        'options': [
                            {'id': 99, 'text': 'Нет', 'position': 2},
                            {'id': 98, 'text': 'Да', 'position': 1},
                        ],
                        'branches': [{'id': 11, 'option_id': 98, 'to_placement_id': 302}],
                    },
                    {
                        'placement_id': 304, 'question_id': 24, 'position': 2,
                        'text': 'Какие функции используете?', 'type': 'multi_choice',
                        'is_required': False,
                        'options': [
                            {'id': 77, 'text': 'Доставка', 'position': 2},
                            {'id': 76, 'text': 'Оплата', 'position': 1},
                        ],
                        'branches': [],
                    },
                ],
            },
        ],
    }


def test_render_order_and_all_four_types():
    result = render_survey_text(
        snapshot(),
        scale_configs={22: {'min': 1, 'max': 5,
                            'labels': {'1': 'Совсем нет', '5': 'Полностью'}}},
    )
    assert result.index('Раздел 1. Покупки') < result.index('Раздел 2. Удовлетворённость')
    assert result.index('1. Покупали ли') < result.index('2. Какие функции')
    assert result.index('2. Какие функции') < result.index('3. Удобен')
    assert result.index('3. Удобен') < result.index('4. Что стоит улучшить')
    assert '1) Да\n   2) Нет' in result
    assert '1) Оплата\n   2) Доставка' in result
    assert 'Шкала: от 1 до 5' in result
    assert '1 — Совсем нет' in result
    assert '5 — Полностью' in result
    assert 'Свободный ответ (необязательно)' in result
    assert 'Если «Да» — перейти к вопросу №3' in result
    assert 'Иначе — следующий вопрос по порядку.' in result
    assert result.endswith('\n')
    assert 'is_correct' not in result and 'scores' not in result


def test_no_logic_option_removes_branch_text():
    result = render_survey_text(snapshot(), include_logic=False)
    assert 'Переходы:' not in result
    assert 'перейти к вопросу' not in result


def test_does_not_mutate_snapshot():
    source = snapshot()
    render_survey_text(source)
    assert [s['id'] for s in source['sections']] == [2, 1]


def test_missing_scale_parameters_are_explicit():
    assert 'Шкала: параметры не указаны' in render_survey_text(snapshot())


def test_no_questions_rejected():
    original = snapshot()
    original['sections'] = []
    with pytest.raises(ValueError, match='пустой опросник'):
        render_survey_text(original)


def test_wrong_question_type_rejected():
    original = snapshot()
    original['sections'][0]['questions'][0]['type'] = 'mystery'
    with pytest.raises(ValueError, match='Неподдерживаемый тип'):
        render_survey_text(original)


def test_bad_branch_target_rejected():
    original = snapshot()
    original['sections'][1]['questions'][0]['branches'][0]['to_placement_id'] = 99999
    with pytest.raises(ValueError, match='отсутствующее включение'):
        render_survey_text(original)


def test_backward_branch_rejected():
    original = snapshot()
    original['sections'][1]['questions'][0]['branches'][0]['to_placement_id'] = 301
    with pytest.raises(ValueError, match='обратный'):
        render_survey_text(original)


def test_missing_option_branch_rejected():
    original = snapshot()
    original['sections'][1]['questions'][0]['branches'][0]['option_id'] = 123456
    with pytest.raises(ValueError, match='отсутствующий вариант'):
        render_survey_text(original)


def test_duplicate_placement_rejected():
    original = snapshot()
    original['sections'][0]['questions'][0]['placement_id'] = 301
    with pytest.raises(ValueError, match='повторяется'):
        render_survey_text(original)


def test_multiline_text_and_unicode():
    original = snapshot()
    original['sections'][1]['questions'][0]['text'] = 'Оцените сервис:\r\nскорость и качество'
    text = render_survey_text(original)
    assert '1. Оцените сервис:\n   скорость и качество' in text


def test_atomic_write_prevents_overwrite(tmp_path):
    path = tmp_path / 'опрос.txt'
    _atomic_write(path, 'Первый\n', overwrite=False)
    with pytest.raises(FileExistsError):
        _atomic_write(path, 'Второй\n', overwrite=False)
    assert path.read_text(encoding='utf-8') == 'Первый\n'
    _atomic_write(path, 'Второй\n', overwrite=True)
    assert path.read_text(encoding='utf-8') == 'Второй\n'
    assert not list(tmp_path.glob('*.tmp'))
