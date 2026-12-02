"""Задача #23: экспорт собранного опросника в UTF-8 TXT.

Использует get_survey_structure() из задачи #21 и существующую ORM-модель
Question (только для параметров шкалы). БД не изменяет, commit() не вызывает.

В TXT намеренно не публикуются правильные ответы, rubric, LLM-метрики и
цитаты источников: это анкета для респондента, не отчёт о генерации.
"""

from collections.abc import Mapping
from pathlib import Path
from typing import Any
import os
import tempfile

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Question
from .survey_builder import get_survey_structure


TYPE_LABELS = {
    'single_choice': 'Выберите один вариант ответа',
    'multi_choice': 'Выберите все подходящие варианты',
    'scale': 'Оцените по шкале',
    'open': 'Свободный ответ',
}


def _lines(value: object, *, prefix: str = '') -> list[str]:
    """Строки пользовательского текста с одинаковыми отступами и окончаниями."""
    text = str(value).replace('\r\n', '\n').replace('\r', '\n').strip()
    return [prefix + line.rstrip() for line in text.split('\n')] if text else []


def _scale_lines(config: object) -> list[str]:
    """Формат шкалы из Question.scale_config потока B (min/max/labels)."""
    if not isinstance(config, Mapping):
        return ['    Шкала: параметры не указаны']
    minimum = config.get('min')
    maximum = config.get('max')
    if minimum is not None and maximum is not None:
        lines = [f'    Шкала: от {minimum} до {maximum}']
    else:
        lines = ['    Шкала: параметры не указаны']
    labels = config.get('labels', {})
    if isinstance(labels, Mapping):
        for boundary in (minimum, maximum):
            if boundary is not None:
                label = labels.get(str(boundary), labels.get(boundary))
                if label is not None and str(label).strip():
                    label_lines = _lines(f'{boundary} — {label}', prefix='      ')
                    lines.extend(label_lines)
    return lines


def render_survey_text(
    structure: Mapping[str, Any],
    *,
    scale_configs: Mapping[int, Mapping[str, Any] | None] | None = None,
    include_logic: bool = True,
) -> str:
    """Сформировать TXT из снимка get_survey_structure() (без БД/файлов).

    Номера вопросов сквозные, согласно порядку секций и включений.
    ID включений/вариантов используются только для разрешения переходов;
    в опубликованном тексте отображаются номера вопросов и варианты ответа.
    """
    title = structure.get('title')
    if not isinstance(title, str) or not title.strip():
        raise ValueError('У опросника отсутствует название')
    sections = sorted(structure.get('sections', []), key=lambda s: (s['position'], s['id']))
    placements = [
        item
        for section in sections
        for item in sorted(section.get('questions', []), key=lambda q: (q['position'], q['placement_id']))
    ]
    if not placements:
        raise ValueError('Нельзя экспортировать пустой опросник: нет вопросов')

    number_by_placement: dict[int, int] = {}
    for number, item in enumerate(placements, 1):
        placement_id = item['placement_id']
        if placement_id in number_by_placement:
            raise ValueError(f'В структуре повторяется placement_id={placement_id}')
        number_by_placement[placement_id] = number

    lines: list[str] = list(_lines(title))
    lines.append('=' * max(len(title), 12))
    description = structure.get('description')
    if description:
        lines.extend(_lines(description))
    lines.append('')

    for section_number, section in enumerate(sections, 1):
        lines.extend(_lines(f'Раздел {section_number}. {section["title"]}'))
        if section.get('description'):
            lines.extend(_lines(section['description']))
        lines.append('')

        for item in sorted(section.get('questions', []), key=lambda q: (q['position'], q['placement_id'])):
            question_number = number_by_placement[item['placement_id']]
            question_type = item['type']
            if question_type not in TYPE_LABELS:
                raise ValueError(f'Неподдерживаемый тип вопроса: {question_type}')
            question_lines = _lines(item['text'])
            if not question_lines:
                raise ValueError(f'У вопроса №{question_number} отсутствует текст')
            lines.append(f'{question_number}. {question_lines[0]}')
            lines.extend('   ' + line for line in question_lines[1:])
            lines.append(f'   {TYPE_LABELS[question_type]}' + ('' if item['is_required'] else ' (необязательно)'))

            options = sorted(item.get('options', []), key=lambda o: (o['position'], o['id']))
            if question_type in ('single_choice', 'multi_choice'):
                if not options:
                    raise ValueError(f'У вопроса №{question_number} нет вариантов ответа')
                for option_number, option in enumerate(options, 1):
                    option_lines = _lines(option['text'])
                    if not option_lines:
                        raise ValueError(f'Пустой вариант ответа у вопроса №{question_number}')
                    lines.append(f'   {option_number}) {option_lines[0]}')
                    lines.extend('      ' + line for line in option_lines[1:])
            elif question_type == 'scale':
                scale = (scale_configs or {}).get(item['question_id'])
                lines.extend(_scale_lines(scale))
            else:  # open
                lines.append('   Ответ: __________________________________________')

            if include_logic:
                rules = item.get('branches', [])
                if rules:
                    if question_type != 'single_choice':
                        raise ValueError('Условный переход допустим только для single_choice')
                    options_by_id = {option['id']: option['text'] for option in options}
                    lines.append('   Переходы:')
                    for rule in rules:
                        option_id = rule['option_id']
                        target_id = rule['to_placement_id']
                        if option_id not in options_by_id:
                            raise ValueError(f'Переход ссылается на отсутствующий вариант #{option_id}')
                        if target_id not in number_by_placement:
                            raise ValueError(f'Переход ссылается на отсутствующее включение #{target_id}')
                        target_number = number_by_placement[target_id]
                        if target_number <= question_number:
                            raise ValueError('Найден обратный или циклический переход')
                        lines.extend(_lines(
                            f'Если «{options_by_id[option_id]}» — перейти к вопросу №{target_number}',
                            prefix='   ',
                        ))
                    lines.append('   Иначе — следующий вопрос по порядку.')
            lines.append('')

    return '\n'.join(lines).rstrip() + '\n'


def _atomic_write(path: Path, data: str, *, overwrite: bool) -> None:
    """Не перезаписывать файл случайно; не оставлять обрезанный файл при сбое.

    Отдельный временный файл в целевом каталоге: атомарный rename на том же FS.
    В режиме без overwrite применяем hard link, который не заменяет цель.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, staging_name = tempfile.mkstemp(prefix=f'.{path.stem}.', suffix='.tmp', dir=path.parent)
    staging = Path(staging_name)
    try:
        with os.fdopen(fd, mode='w', encoding='utf-8', newline='\n') as stream:
            stream.write(data)
        if overwrite:
            os.replace(staging, path)
        else:
            os.link(staging, path)  # FileExistsError, если файл уже существует
    finally:
        staging.unlink(missing_ok=True)


def export_survey_to_txt(
    session: Session,
    survey_id: int,
    output_path: str | Path,
    *,
    include_logic: bool = True,
    overwrite: bool = False,
) -> Path:
    """Прочитать опрос и записать UTF-8 файл. Запросы к БД только SELECT.

    Не создаёт и не изменяет таблицы, commit() не вызывает.
    Запускать в окружении src.db.connection.SessionLocal / session_scope.
    """
    if not isinstance(survey_id, int) or isinstance(survey_id, bool) or survey_id < 1:
        raise ValueError('survey_id должен быть положительным целым числом')
    path = Path(output_path).expanduser()
    if path.suffix.lower() != '.txt':
        raise ValueError('Для экспорта требуется файл с расширением .txt')
    if not overwrite and path.exists():
        raise FileExistsError(f'Файл уже существует: {path}. Для замены используйте overwrite=True')

    structure = get_survey_structure(session, survey_id)
    scale_ids = {
        item['question_id']
        for section in structure['sections']
        for item in section['questions']
        if item['type'] == 'scale'
    }
    configs: dict[int, Mapping[str, Any] | None] = {}
    if scale_ids:
        for q in session.scalars(select(Question).where(Question.id.in_(scale_ids))):
            configs[q.id] = q.scale_config

    content = render_survey_text(structure, scale_configs=configs, include_logic=include_logic)
    _atomic_write(path, content, overwrite=overwrite)
    return path
