from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.entities.grading_scheme import GradingScheme
from app.domain.value_objects import Weight
from app.models.grading_models import GradingSchemeModel
from app.repositories.interfaces.scheme_repository import ISchemeRepository


class SqlAlchemySchemeRepository(ISchemeRepository):
    """Implémentation SQLAlchemy du dépôt des barèmes d'UE."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_by_course_id(self, course_id: UUID) -> GradingScheme | None:
        stmt = select(GradingSchemeModel).where(GradingSchemeModel.course_id == course_id)
        model = self._session.scalar(stmt)
        if model is None:
            return None
        return GradingScheme(
            id=model.id,
            course_id=model.course_id,
            ue_type=model.ue_type,
            cc_weight=Weight.from_raw(model.cc_weight),
            tp_weight=Weight.from_raw(model.tp_weight),
            exam_weight=Weight.from_raw(model.exam_weight),
            pass_mark=model.pass_mark,
            updated_at=model.updated_at,
        )

    def save(self, scheme: GradingScheme) -> None:
        existing = self._session.scalar(
            select(GradingSchemeModel).where(GradingSchemeModel.course_id == scheme.course_id)
        )
        if existing is None:
            self._session.add(
                GradingSchemeModel(
                    id=scheme.id,
                    course_id=scheme.course_id,
                    ue_type=scheme.ue_type,
                    cc_weight=scheme.cc_weight.value,
                    tp_weight=scheme.tp_weight.value,
                    exam_weight=scheme.exam_weight.value,
                    pass_mark=scheme.pass_mark,
                    updated_at=scheme.updated_at,
                )
            )
        else:
            existing.ue_type = scheme.ue_type
            existing.cc_weight = scheme.cc_weight.value
            existing.tp_weight = scheme.tp_weight.value
            existing.exam_weight = scheme.exam_weight.value
            existing.pass_mark = scheme.pass_mark
            existing.updated_at = scheme.updated_at