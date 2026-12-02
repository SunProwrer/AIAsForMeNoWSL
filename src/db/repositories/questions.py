"""CRUD для банка вопросов (задача #22).

Все функции принимают уже открытую SQLAlchemy Session и НЕ вызывают commit().
Вызывающий код управляет транзакцией через session_scope() из connection.py.
Это позволяет объединять несколько операций в одну атомарную транзакцию.
"""

from collections.abc import Sequence
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..models import Question, QuestionOption, QuestionSource, QuestionType, SurveyLogicRule, SurveyQuestion


VALID_REVIEW_STATUSES = frozenset({'draft', 'approved', 'rejected'})
CHOICE_TYPES = frozenset({'single_choice', 'multi_choice'})


def _nonempty(label: str, value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{label} не может быть пустым')
    return value.strip()


def _question(session: Session, question_id: int) -> Question:
    question = session.get(Question, question_id)
    if question is None:
        raise LookupError(f'Вопрос #{question_id} не найден')
    return question


def _verify_type_and_options(session: Session, type_code: str, options: Sequence[str], scale_config: dict | None) -> None:
    kind = session.get(QuestionType, type_code)
    if kind is None:
        raise ValueError(f'Неизвестный тип вопроса: {type_code}')
    if type_code in CHOICE_TYPES:
        if len(options) < 2:
            raise ValueError('Для single_choice/multi_choice нужно хотя бы два варианта')
        if scale_config is not None:
            raise ValueError('Для вопроса с вариантами scale_config не используется')
    elif options:
        raise ValueError('У open/scale вариантов ответа быть не должно')
    if type_code == 'scale' and not scale_config:
        raise ValueError('Для scale необходимо передать scale_config (словарь с параметрами шкалы)')
    if type_code != 'scale' and scale_config is not None:
        raise ValueError('scale_config допустим только для типа scale')


def create_manual_question(
    session: Session,
    *,
    text: str,
    question_type_code: str,
    options: Sequence[str] = (),
    scale_config: dict[str, Any] | None = None,
) -> Question:
    """Создать ручной вопрос и его варианты, вернуть ORM-объект с id."""
    clean_text = _nonempty('Текст вопроса', text)
    cleaned_options = [_nonempty('Текст варианта', opt) for opt in options]
    _verify_type_and_options(session, question_type_code, cleaned_options, scale_config)

    question = Question(
        question_text=clean_text,
        question_type_code=question_type_code,
        origin='manual',
        review_status='draft',
        scale_config=scale_config,
    )
    session.add(question)
    session.flush()  # id появится до завершения транзакции

    for pos, option_text in enumerate(cleaned_options, 1):
        session.add(QuestionOption(
            question_id=question.id, option_text=option_text, position=pos,
        ))
    session.flush()
    return question


def get_question(session: Session, question_id: int) -> Question | None:
    """Вернуть вопрос, если существует."""
    return session.get(Question, question_id)


def list_questions(
    session: Session, *, review_status: str | None = None,
    limit: int = 100, offset: int = 0,
) -> list[Question]:
    if not 1 <= limit <= 500 or offset < 0:
        raise ValueError('limit должен быть 1–500, offset >= 0')
    stmt = select(Question)
    if review_status is not None:
        if review_status not in VALID_REVIEW_STATUSES:
            raise ValueError('Недопустимый статус проверки вопроса')
        stmt = stmt.where(Question.review_status == review_status)
    stmt = stmt.order_by(Question.id).limit(limit).offset(offset)
    return list(session.scalars(stmt))


def list_options(session: Session, question_id: int) -> list[QuestionOption]:
    _question(session, question_id)
    stmt = select(QuestionOption).where(QuestionOption.question_id == question_id).order_by(QuestionOption.position)
    return list(session.scalars(stmt))


def update_question(
    session: Session, question_id: int, *,
    text: str | None = None, review_status: str | None = None,
) -> Question:
    """Изменить формулировку или статус. Тип меняется отдельной операцией позднее."""
    question = _question(session, question_id)
    if text is not None:
        question.question_text = _nonempty('Текст вопроса', text)
    if review_status is not None:
        if review_status not in VALID_REVIEW_STATUSES:
            raise ValueError('review_status должен быть draft/approved/rejected')
        question.review_status = review_status
    session.flush()
    return question


def replace_options(session: Session, question_id: int, options: Sequence[str]) -> list[QuestionOption]:
    """Заменить варианты ответа, если на старые не ссылаются правила переходов."""
    question = _question(session, question_id)
    cleaned = [_nonempty('Текст варианта', text) for text in options]
    if question.question_type_code not in CHOICE_TYPES:
        raise ValueError('Варианты ответа поддерживаются только для single_choice/multi_choice')
    if len(cleaned) < 2:
        raise ValueError('Нужно хотя бы два варианта ответа')
    rules_count = session.scalar(
        select(func.count()).select_from(SurveyLogicRule)
        .join(QuestionOption, SurveyLogicRule.option_id == QuestionOption.id)
        .where(QuestionOption.question_id == question_id)
    )
    if rules_count:
        raise ValueError('Нельзя заменить варианты: на них ссылаются правила переходов')
    # Варианты могут иметь внешние данные генератора. Операция используется
    # только для ручных вопросов, иначе метаданные внешних вариантов потеряются.
    if question.origin != 'manual':
        raise ValueError('Для generated-вопросов используйте редактирование отдельных вариантов')
    session.execute(delete(QuestionOption).where(QuestionOption.question_id == question_id))
    created = []
    for pos, item in enumerate(cleaned, 1):
        obj = QuestionOption(question_id=question_id, option_text=item, position=pos)
        session.add(obj)
        created.append(obj)
    session.flush()
    return created


def add_page_source(
    session: Session, question_id: int, *, document_page_id: int,
    fragment_text: str = '', start_offset: int | None = None, end_offset: int | None = None,
) -> QuestionSource:
    """Ручная привязка к странице (полная интеграция с chunk_id — позже)."""
    _question(session, question_id)
    if (start_offset is None) != (end_offset is None):
        raise ValueError('start_offset и end_offset нужно задавать вместе')
    if start_offset is not None and (start_offset < 0 or end_offset <= start_offset):
        raise ValueError('Неверные смещения фрагмента')
    source = QuestionSource(
        question_id=question_id, document_page_id=document_page_id,
        fragment_text=fragment_text, start_offset=start_offset, end_offset=end_offset,
    )
    session.add(source)
    session.flush()
    return source


def delete_question(session: Session, question_id: int) -> None:
    """Удалить вопрос, только если он нигде не используется в опросах."""
    question = _question(session, question_id)
    usage_count = session.scalar(
        select(func.count()).select_from(SurveyQuestion)
        .where(SurveyQuestion.question_id == question_id)
    )
    if usage_count:
        raise ValueError('Нельзя удалить вопрос: он используется в опросе. Сначала удалите его из секций.')
    session.delete(question)
    session.flush()
