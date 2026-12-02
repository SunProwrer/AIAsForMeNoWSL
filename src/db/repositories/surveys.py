"""CRUD для опросников и секций (задача #22; базовые операции #21)."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Question, Survey, SurveySection, SurveyQuestion


VALID_SURVEY_STATUSES = frozenset({'draft', 'final', 'archived'})


def _title(value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError('Название не может быть пустым')
    return value.strip()


def _survey(session: Session, survey_id: int) -> Survey:
    obj = session.get(Survey, survey_id)
    if obj is None:
        raise LookupError(f'Опрос #{survey_id} не найден')
    return obj


def _section(session: Session, section_id: int) -> SurveySection:
    obj = session.get(SurveySection, section_id)
    if obj is None:
        raise LookupError(f'Секция #{section_id} не найдена')
    return obj


def create_survey(session: Session, *, title: str, description: str | None = None) -> Survey:
    obj = Survey(title=_title(title), description=description, status='draft')
    session.add(obj)
    session.flush()
    return obj


def get_survey(session: Session, survey_id: int) -> Survey | None:
    return session.get(Survey, survey_id)


def list_surveys(session: Session, *, limit: int = 100, offset: int = 0) -> list[Survey]:
    if not 1 <= limit <= 500 or offset < 0:
        raise ValueError('limit должен быть 1–500, offset >= 0')
    return list(session.scalars(select(Survey).order_by(Survey.id).limit(limit).offset(offset)))


def update_survey(
    session: Session, survey_id: int, *,
    title: str | None = None, description: str | None = None,
    status: str | None = None,
) -> Survey:
    obj = _survey(session, survey_id)
    if title is not None:
        obj.title = _title(title)
    if description is not None:
        obj.description = description
    if status is not None:
        if status not in VALID_SURVEY_STATUSES:
            raise ValueError('status должен быть draft/final/archived')
        obj.status = status
    session.flush()
    return obj


def delete_survey(session: Session, survey_id: int) -> None:
    obj = _survey(session, survey_id)
    # ON DELETE CASCADE в PostgreSQL удалит секции и включения вопросов,
    # но сами вопросы из общего банка останутся.
    session.delete(obj)
    session.flush()


def create_section(
    session: Session, *, survey_id: int, title: str, description: str | None = None,
) -> SurveySection:
    _survey(session, survey_id)
    next_position = (session.scalar(
        select(func.max(SurveySection.position)).where(SurveySection.survey_id == survey_id)
    ) or 0) + 1
    obj = SurveySection(survey_id=survey_id, title=_title(title), description=description, position=next_position)
    session.add(obj)
    session.flush()
    return obj


def list_sections(session: Session, survey_id: int) -> list[SurveySection]:
    _survey(session, survey_id)
    stmt = select(SurveySection).where(SurveySection.survey_id == survey_id).order_by(SurveySection.position)
    return list(session.scalars(stmt))


def update_section(session: Session, section_id: int, *, title: str) -> SurveySection:
    obj = _section(session, section_id)
    obj.title = _title(title)
    session.flush()
    return obj


def delete_section(session: Session, section_id: int) -> None:
    obj = _section(session, section_id)
    session.delete(obj)
    session.flush()
    # Позиции оставшихся секций могут иметь пропуски; компактизация
    # и drag-and-drop порядок войдут в отдельную задачу #21.


def add_question_to_section(
    session: Session, *, section_id: int, question_id: int, is_required: bool = True,
) -> SurveyQuestion:
    _section(session, section_id)
    if session.get(Question, question_id) is None:
        raise LookupError(f'Вопрос #{question_id} не найден')
    next_position = (session.scalar(
        select(func.max(SurveyQuestion.position)).where(SurveyQuestion.section_id == section_id)
    ) or 0) + 1
    obj = SurveyQuestion(
        section_id=section_id, question_id=question_id,
        position=next_position, is_required=is_required,
    )
    session.add(obj)
    session.flush()
    return obj


def list_section_questions(session: Session, section_id: int) -> list[SurveyQuestion]:
    _section(session, section_id)
    stmt = select(SurveyQuestion).where(SurveyQuestion.section_id == section_id).order_by(SurveyQuestion.position)
    return list(session.scalars(stmt))


def remove_question_from_section(session: Session, survey_question_id: int) -> None:
    """Удалить включение вопроса; сам вопрос останется в общем банке."""
    obj = session.get(SurveyQuestion, survey_question_id)
    if obj is None:
        raise LookupError(f'Включение вопроса #{survey_question_id} не найдено')
    session.delete(obj)
    session.flush()
