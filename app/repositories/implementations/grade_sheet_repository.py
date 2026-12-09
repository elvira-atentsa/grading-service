from __future__ import annotations

from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session, selectinload

from app.domain.entities.evaluation import Evaluation
from app.domain.entities.grade_sheet import GradeSheet
from app.domain.states import GradeSheetStatus
from app.domain.value_objects import Score
from app.models.grading_models import EvaluationModel, GradeSheetModel
from app.repositories.interfaces.grade_sheet_repository import IGradeSheetRepository


class OptimisticLockError(Exception):
    """Levée lorsque la version attendue d'une fiche ne correspond plus en base."""


def _to_domain(model: GradeSheetModel) -> GradeSheet:
    evaluations: dict[str, Evaluation] = {}
    for ev_model in model.evaluations:
        score = Score.absent() if ev_model.is_absent else Score.from_raw(ev_model.score)
        ev = Evaluation(
            id=ev_model.id,
            sheet_id=ev_model.sheet_id,
            eval_type=ev_model.eval_type,
            score=score,
            entered_by=ev_model.entered_by,
            entered_at=ev_model.entered_at,
        )
        evaluations[ev.eval_type.value] = ev

    return GradeSheet(
        id=model.id,
        student_id=model.student_id,
        course_id=model.course_id,
        academic_year=model.academic_year,
        status=model.status,
        average=model.average,
        ue_validated=model.ue_validated,
        credits_earned=model.credits_earned,
        version=model.version,
        created_at=model.created_at,
        updated_at=model.updated_at,
        published_at=model.published_at,
        evaluations=evaluations,
    )


class SqlAlchemyGradeSheetRepository(IGradeSheetRepository):
    """Implémentation SQLAlchemy du dépôt des fiches de notes."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_by_id(self, sheet_id: UUID) -> GradeSheet | None:
        stmt = (
            select(GradeSheetModel)
            .options(selectinload(GradeSheetModel.evaluations))
            .where(GradeSheetModel.id == sheet_id)
        )
        model = self._session.scalar(stmt)
        return _to_domain(model) if model else None

    def get_by_student_course_year(
        self,
        student_id: str,
        course_id: UUID,
        academic_year: str,
    ) -> GradeSheet | None:
        stmt = (
            select(GradeSheetModel)
            .options(selectinload(GradeSheetModel.evaluations))
            .where(
                GradeSheetModel.student_id == student_id,
                GradeSheetModel.course_id == course_id,
                GradeSheetModel.academic_year == academic_year,
            )
        )
        model = self._session.scalar(stmt)
        return _to_domain(model) if model else None

    def list_filtered(
        self,
        course_id: UUID | None = None,
        academic_year: str | None = None,
        status: GradeSheetStatus | None = None,
        student_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[GradeSheet]:
        stmt = select(GradeSheetModel).options(selectinload(GradeSheetModel.evaluations))
        if course_id is not None:
            stmt = stmt.where(GradeSheetModel.course_id == course_id)
        if academic_year is not None:
            stmt = stmt.where(GradeSheetModel.academic_year == academic_year)
        if status is not None:
            stmt = stmt.where(GradeSheetModel.status == status)
        if student_id is not None:
            stmt = stmt.where(GradeSheetModel.student_id == student_id)

        stmt = stmt.limit(limit).offset(offset)
        models = self._session.scalars(stmt).all()
        return [_to_domain(m) for m in models]

    def add(self, sheet: GradeSheet) -> None:
        model = GradeSheetModel(
            id=sheet.id,
            student_id=sheet.student_id,
            course_id=sheet.course_id,
            academic_year=sheet.academic_year,
            status=sheet.status,
            average=sheet.average,
            ue_validated=sheet.ue_validated,
            credits_earned=sheet.credits_earned,
            version=sheet.version,
            published_at=sheet.published_at,
            created_at=sheet.created_at,
            updated_at=sheet.updated_at,
        )
        for ev in sheet.evaluations.values():
            model.evaluations.append(
                EvaluationModel(
                    id=ev.id,
                    sheet_id=sheet.id,
                    eval_type=ev.eval_type,
                    score=ev.score.value,
                    is_absent=ev.score.is_absent,
                    entered_by=ev.entered_by,
                    entered_at=ev.entered_at,
                )
            )
        self._session.add(model)

    def save(self, sheet: GradeSheet, expected_version: int | None = None) -> None:
        # Si sheet.version a déjà été incrémentée en mémoire (+1 par rapport à la version initiale),
        # la version précédente en base est sheet.version - 1 (sauf si expected_version est explicitement donnée).
        current_db_version = expected_version if expected_version is not None else (sheet.version - 1)

        stmt = (
            update(GradeSheetModel)
            .where(
                GradeSheetModel.id == sheet.id,
                GradeSheetModel.version == current_db_version,
            )
            .values(
                status=sheet.status,
                average=sheet.average,
                ue_validated=sheet.ue_validated,
                credits_earned=sheet.credits_earned,
                version=sheet.version,
                published_at=sheet.published_at,
                updated_at=sheet.updated_at,
            )
        )
        result = self._session.execute(stmt)
        if result.rowcount == 0:
            raise OptimisticLockError(
                f"Conflit de concurrence optimiste sur la fiche {sheet.id} (version attendue : {current_db_version})."
            )

        # Synchronisation simple des évaluations de la fiche
        existing_models = {
            m.eval_type: m
            for m in self._session.scalars(
                select(EvaluationModel).where(EvaluationModel.sheet_id == sheet.id)
            ).all()
        }
        for ev in sheet.evaluations.values():
            if ev.eval_type in existing_models:
                m = existing_models[ev.eval_type]
                m.score = ev.score.value
                m.is_absent = ev.score.is_absent
                m.entered_by = ev.entered_by
                m.entered_at = ev.entered_at
            else:
                self._session.add(
                    EvaluationModel(
                        id=ev.id,
                        sheet_id=sheet.id,
                        eval_type=ev.eval_type,
                        score=ev.score.value,
                        is_absent=ev.score.is_absent,
                        entered_by=ev.entered_by,
                        entered_at=ev.entered_at,
                    )
                )