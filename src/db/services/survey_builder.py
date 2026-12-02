"""Задача #21 — сборка опросника из банка вопросов.

Поддерживаются:
* упорядочивание секций и включений вопросов;
* перенос включения вопроса между секциями одного опроса;
* удаление с уплотнением позиций;
* условные переходы по ответам на single_choice;
* получение структуры опросника и определение следующего вопроса.

Работает с уже созданной PostgreSQL-схемой v2 (без миграций).
Все функции принимают SQLAlchemy Session и НЕ вызывают commit().
Вызывайте их из session_scope(), чтобы ошибки приводили к rollback.

Важно: survey_question_id (ID включения) — НЕ question_id из банка вопросов.
Один Question может быть размещён многократно, и у каждого размещения
собственный ID и собственные правила переходов.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (
    Question,
    QuestionOption,
    Survey,
    SurveySection,
    SurveyQuestion,
    SurveyLogicRule,
)


def _get_or_raise(session: Session, model: type, record_id: int, label: str):
    obj = session.get(model, record_id)
    if obj is None:
        raise LookupError(f"{label} #{record_id} не найден")
    return obj


def _lock_survey(session: Session, survey_id: int) -> None:
    """Сериализовать операции сборки одного опроса (PostgreSQL row lock).

    Все изменения позиции/правил в этом сервисе блокируют строку surveys.
    Для полной защиты от конкуренции другие пишущие модули должны соблюдать
    этот же протокол (старый CRUD v1 блокировку не использует).
    """
    found = session.scalar(
        select(Survey.id).where(Survey.id == survey_id).with_for_update()
    )
    if found is None:
        raise LookupError(f"Опрос #{survey_id} не найден")


def _sections(session: Session, survey_id: int) -> list[SurveySection]:
    return list(session.scalars(
        select(SurveySection)
        .where(SurveySection.survey_id == survey_id)
        .order_by(SurveySection.position, SurveySection.id)
    ))


def _placements(session: Session, section_id: int) -> list[SurveyQuestion]:
    return list(session.scalars(
        select(SurveyQuestion)
        .where(SurveyQuestion.section_id == section_id)
        .order_by(SurveyQuestion.position, SurveyQuestion.id)
    ))


def _validate_order(expected_ids: Sequence[int], requested_ids: Sequence[int]) -> None:
    """Требовать все ID ровно по одному разу, без потерь и повторов."""
    if len(requested_ids) != len(expected_ids) or set(requested_ids) != set(expected_ids):
        raise ValueError(
            "Порядок должен содержать все существующие ID ровно по одному разу: "
            f"ожидалось {list(expected_ids)}, получено {list(requested_ids)}"
        )


def _insert_at(ordered_ids: Sequence[int], moved_id: int, position: int) -> list[int]:
    """Вернуть новый порядок, позиция 1-based в ИТОГОВОМ списке."""
    if moved_id not in ordered_ids:
        raise ValueError("Перемещаемого включения вопроса нет в списке")
    if not isinstance(position, int) or isinstance(position, bool) or not 1 <= position <= len(ordered_ids):
        raise ValueError(f"Позиция должна быть от 1 до {len(ordered_ids)}")
    result = [value for value in ordered_ids if value != moved_id]
    result.insert(position - 1, moved_id)
    return result


def _renumber(session: Session, items: Sequence, ordered_ids: Sequence[int]) -> None:
    """Перенумеровать в два этапа, не нарушив UNIQUE(section_id, position).

    PostgreSQL проверяет уникальность немедленно. Наивная перестановка 1<->2
    вызывает UniqueViolation. Сначала временно переносим все позиции за
    текущий максимум, затем присваиваем окончательные 1..N.
    """
    if not items:
        return
    by_id = {obj.id: obj for obj in items}
    _validate_order(list(by_id), list(ordered_ids))
    start = max(obj.position for obj in items)
    for i, obj in enumerate(items, start=1):
        obj.position = start + i
    session.flush()
    for pos, item_id in enumerate(ordered_ids, start=1):
        by_id[item_id].position = pos
    session.flush()


def _flow_ids(session: Session, survey_id: int) -> list[int]:
    """Линейный порядок включений вопросов во всех секциях опроса."""
    return list(session.scalars(
        select(SurveyQuestion.id)
        .join(SurveySection, SurveySection.id == SurveyQuestion.section_id)
        .where(SurveySection.survey_id == survey_id)
        .order_by(SurveySection.position, SurveyQuestion.position,
                  SurveySection.id, SurveyQuestion.id)
    ))


def _validate_forward_rules(session: Session, survey_id: int) -> None:
    """Убедиться, что после перестановок переходы по-прежнему идут вперёд.

    Направление только вперёд исключает циклы и повторные прохождения.
    При ошибке вызвавшая сторона должна откатить транзакцию.
    """
    ids = _flow_ids(session, survey_id)
    if not ids:
        return
    rank = {item_id: i for i, item_id in enumerate(ids)}
    rules = session.scalars(
        select(SurveyLogicRule).where(SurveyLogicRule.from_survey_question_id.in_(ids))
    ).all()
    for rule in rules:
        if rule.to_survey_question_id not in rank or rank[rule.to_survey_question_id] <= rank[rule.from_survey_question_id]:
            raise ValueError(
                f"Перестановка создаёт обратный переход по правилу #{rule.id}. "
                "Сначала удалите/измените правило перехода."
            )


def reorder_sections(session: Session, survey_id: int, ordered_section_ids: Sequence[int]) -> list[SurveySection]:
    """Установить точный порядок секций опроса (перестановка всех ID)."""
    _lock_survey(session, survey_id)
    items = _sections(session, survey_id)
    _validate_order([x.id for x in items], list(ordered_section_ids))
    _renumber(session, items, list(ordered_section_ids))
    _validate_forward_rules(session, survey_id)
    return _sections(session, survey_id)


def reorder_questions(session: Session, section_id: int, ordered_placement_ids: Sequence[int]) -> list[SurveyQuestion]:
    """Изменить порядок включений вопросов внутри секции, не меняя Question."""
    section = _get_or_raise(session, SurveySection, section_id, 'Секция')
    _lock_survey(session, section.survey_id)
    items = _placements(session, section_id)
    _validate_order([x.id for x in items], list(ordered_placement_ids))
    _renumber(session, items, list(ordered_placement_ids))
    _validate_forward_rules(session, section.survey_id)
    return _placements(session, section_id)


def move_question(
    session: Session, placement_id: int, target_section_id: int, position: int,
) -> SurveyQuestion:
    """Перенести включение в заданную секцию того же опроса.

    ``position`` отсчитывается от 1 в итоговом списке целевой секции.
    ID размещения и созданные ранее ссылки на него сохраняются.
    """
    item = _get_or_raise(session, SurveyQuestion, placement_id, 'Включение вопроса')
    source_section = _get_or_raise(session, SurveySection, item.section_id, 'Исходная секция')
    target_section = _get_or_raise(session, SurveySection, target_section_id, 'Целевая секция')
    if source_section.survey_id != target_section.survey_id:
        raise ValueError('Нельзя перенести вопрос в секцию другого опроса')
    survey_id = source_section.survey_id
    _lock_survey(session, survey_id)

    # Перечитываем после блокировки — получаем порядок на текущий момент.
    source_items = _placements(session, source_section.id)
    target_items = _placements(session, target_section.id)
    if source_section.id == target_section.id:
        desired = _insert_at([x.id for x in source_items], item.id, position)
        _renumber(session, source_items, desired)
    else:
        if not isinstance(position, int) or isinstance(position, bool) or not 1 <= position <= len(target_items) + 1:
            raise ValueError(f'Позиция должна быть от 1 до {len(target_items) + 1}')
        # Сначала помещаем включение в свободный конец целевой секции.
        item.section_id = target_section.id
        item.position = max((x.position for x in target_items), default=0) + 1
        session.flush()

        # Уплотняем исходную секцию и проставляем нужный порядок целевой.
        remaining_source = _placements(session, source_section.id)
        _renumber(session, remaining_source, [x.id for x in remaining_source])
        updated_target = _placements(session, target_section.id)
        new_order = [x.id for x in target_items]
        new_order.insert(position - 1, item.id)
        _renumber(session, updated_target, new_order)

    _validate_forward_rules(session, survey_id)
    return item


def remove_placement(session: Session, placement_id: int) -> None:
    """Удалить включение вопроса и уплотнить позиции; банк вопросов не трогать."""
    item = _get_or_raise(session, SurveyQuestion, placement_id, 'Включение вопроса')
    section = _get_or_raise(session, SurveySection, item.section_id, 'Секция')
    _lock_survey(session, section.survey_id)
    session.delete(item)
    session.flush()  # Правила с from/to на это включение удалятся по ON DELETE CASCADE
    remaining = _placements(session, section.id)
    _renumber(session, remaining, [x.id for x in remaining])
    _validate_forward_rules(session, section.survey_id)


def remove_section(session: Session, section_id: int) -> None:
    """Удалить секцию, её включения и связанные правила; уплотнить порядок секций."""
    section = _get_or_raise(session, SurveySection, section_id, 'Секция')
    survey_id = section.survey_id
    _lock_survey(session, survey_id)
    session.delete(section)
    session.flush()
    remaining = _sections(session, survey_id)
    _renumber(session, remaining, [x.id for x in remaining])
    _validate_forward_rules(session, survey_id)


def add_or_update_branch(
    session: Session, *, from_placement_id: int, option_id: int,
    to_placement_id: int,
) -> SurveyLogicRule:
    """Переход по варианту single_choice; при повторном вызове заменяет цель.

    Для MVP допускаем только переходы ВПЕРЁД в текущем порядке опроса.
    Если не сработало ни одно правило, порядок обычный последовательный.
    """
    source = _get_or_raise(session, SurveyQuestion, from_placement_id, 'Исходное включение')
    target = _get_or_raise(session, SurveyQuestion, to_placement_id, 'Целевое включение')
    source_section = _get_or_raise(session, SurveySection, source.section_id, 'Секция источника')
    target_section = _get_or_raise(session, SurveySection, target.section_id, 'Секция назначения')
    if source_section.survey_id != target_section.survey_id:
        raise ValueError('Переходы между разными опросами запрещены')
    _lock_survey(session, source_section.survey_id)
    question = _get_or_raise(session, Question, source.question_id, 'Вопрос')
    if question.question_type_code != 'single_choice':
        raise ValueError('Условный переход возможен только из single_choice')
    option = _get_or_raise(session, QuestionOption, option_id, 'Вариант ответа')
    if option.question_id != question.id:
        raise ValueError('Вариант ответа не принадлежит исходному вопросу')
    flow = _flow_ids(session, source_section.survey_id)
    if flow.index(to_placement_id) <= flow.index(from_placement_id):
        raise ValueError('Переход должен вести к последующему вопросу; обратные переходы запрещены')

    rule = session.scalar(
        select(SurveyLogicRule).where(
            SurveyLogicRule.from_survey_question_id == from_placement_id,
            SurveyLogicRule.option_id == option_id,
        )
    )
    if rule is None:
        rule = SurveyLogicRule(
            from_survey_question_id=from_placement_id,
            option_id=option_id,
            to_survey_question_id=to_placement_id,
        )
        session.add(rule)
    else:
        rule.to_survey_question_id = to_placement_id
    session.flush()  # Дополнительная проверка в триггере PostgreSQL
    return rule


def delete_branch(session: Session, rule_id: int) -> None:
    rule = _get_or_raise(session, SurveyLogicRule, rule_id, 'Правило перехода')
    source = _get_or_raise(session, SurveyQuestion, rule.from_survey_question_id, 'Исходное включение')
    section = _get_or_raise(session, SurveySection, source.section_id, 'Секция')
    _lock_survey(session, section.survey_id)
    session.delete(rule)
    session.flush()


def get_survey_structure(session: Session, survey_id: int) -> dict[str, Any]:
    """Получить JSON-совместимый снимок опроса, включая секции и правила."""
    survey = _get_or_raise(session, Survey, survey_id, 'Опрос')
    sections = _sections(session, survey_id)
    placements = [p for sec in sections for p in _placements(session, sec.id)]
    question_ids = {p.question_id for p in placements}
    q_map = {q.id: q for q in session.scalars(
        select(Question).where(Question.id.in_(question_ids))
    )} if question_ids else {}
    options: dict[int, list[dict[str, Any]]] = {}
    if question_ids:
        for opt in session.scalars(
            select(QuestionOption)
            .where(QuestionOption.question_id.in_(question_ids))
            .order_by(QuestionOption.question_id, QuestionOption.position)
        ):
            options.setdefault(opt.question_id, []).append({
                'id': opt.id, 'text': opt.option_text, 'position': opt.position,
            })
    placement_ids = [p.id for p in placements]
    branches: dict[int, list[dict[str, int]]] = {}
    if placement_ids:
        for rule in session.scalars(
            select(SurveyLogicRule)
            .where(SurveyLogicRule.from_survey_question_id.in_(placement_ids))
            .order_by(SurveyLogicRule.id)
        ):
            branches.setdefault(rule.from_survey_question_id, []).append({
                'id': rule.id, 'option_id': rule.option_id,
                'to_placement_id': rule.to_survey_question_id,
            })
    section_data = []
    for sec in sections:
        section_items = []
        for placement in [p for p in placements if p.section_id == sec.id]:
            question = q_map[placement.question_id]
            section_items.append({
                'placement_id': placement.id,
                'question_id': question.id,
                'text': question.question_text,
                'type': question.question_type_code,
                'position': placement.position,
                'is_required': placement.is_required,
                'options': options.get(question.id, []),
                'branches': branches.get(placement.id, []),
            })
        section_data.append({
            'id': sec.id, 'title': sec.title, 'description': sec.description,
            'position': sec.position, 'questions': section_items,
        })
    return {
        'id': survey.id, 'title': survey.title, 'description': survey.description,
        'status': survey.status, 'sections': section_data,
    }


def get_first_question(session: Session, survey_id: int) -> SurveyQuestion | None:
    """Первое включение вопроса; None, если опрос пуст."""
    _get_or_raise(session, Survey, survey_id, 'Опрос')
    flow = _flow_ids(session, survey_id)
    return session.get(SurveyQuestion, flow[0]) if flow else None


def next_question(
    session: Session, *, current_placement_id: int,
    selected_option_id: int | None = None,
) -> SurveyQuestion | None:
    """Вычислить следующий вопрос: правило для выбранного варианта или следующий по порядку.

    Не проверяет заполнение обязательных вопросов: это задача интерфейса.
    Возвращает None, если текущий вопрос последний или ветка завершилась.
    """
    current = _get_or_raise(session, SurveyQuestion, current_placement_id, 'Включение вопроса')
    section = _get_or_raise(session, SurveySection, current.section_id, 'Секция')
    ids = _flow_ids(session, section.survey_id)
    idx = ids.index(current.id)
    if selected_option_id is not None:
        option = _get_or_raise(session, QuestionOption, selected_option_id, 'Вариант ответа')
        if option.question_id != current.question_id:
            raise ValueError('Выбранный вариант не принадлежит текущему вопросу')
        rule = session.scalar(
            select(SurveyLogicRule).where(
                SurveyLogicRule.from_survey_question_id == current.id,
                SurveyLogicRule.option_id == selected_option_id,
            )
        )
        if rule is not None:
            if rule.to_survey_question_id not in ids or ids.index(rule.to_survey_question_id) <= idx:
                raise ValueError('В БД найден некорректный обратный/внешний переход')
            return session.get(SurveyQuestion, rule.to_survey_question_id)
    return session.get(SurveyQuestion, ids[idx + 1]) if idx + 1 < len(ids) else None
