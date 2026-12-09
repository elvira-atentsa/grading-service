from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.domain.entities.evaluation import EvaluationType
from app.domain.entities.grade_sheet import GradeSheet
from app.domain.entities.grading_scheme import GradingScheme
from app.domain.states import GradeSheetStatus
from app.domain.strategies.base import DomainCalculationError
from app.domain.strategies.factory import AverageStrategyFactory
from app.domain.value_objects import Score
from app.models.grading_models import OutboxEventModel
from app.repositories.interfaces.course_ref_repository import CourseRef, ICourseRefRepository
from app.repositories.interfaces.grade_sheet_repository import IGradeSheetRepository
from app.repositories.interfaces.scheme_repository import ISchemeRepository
from app.services.audit_service import AuditService
from app.services.grading_scheme_service import ForbiddenActionError, SchemeNotFoundError


class SheetNotFoundError(Exception):
    """Levée lorsque la fiche de notes demandée n'existe pas."""


class NotCourseTeacherError(Exception):
    """Levée lorsqu'un enseignant tente d'agir sur une UE dont il n'est pas responsable."""


class PublicationConflictError(Exception):
    """Levée lorsque les fiches d'une UE ne sont pas prêtes pour la publication."""


class CourseRefNotFoundError(Exception):
    """Levée lorsque l'UE n'est pas référencée dans le Grading Service."""


class BulkEntryError(Exception):
    """Levée lorsqu'une ligne d'une saisie en lot échoue ; porte l'étudiant et la cause."""

    def __init__(self, student_id: str, cause: Exception) -> None:
        super().__init__(f"Étudiant {student_id} : {cause}")
        self.student_id = student_id
        self.cause = cause


@dataclass(frozen=True)
class BulkEntry:
    """Une ligne de saisie en lot : la note (ou l'absence) d'un étudiant."""

    student_id: str
    raw_score: Decimal | int | str | None
    is_absent: bool = False


def check_teacher_owns_course(
    ref: CourseRef | None,
    course_id: UUID,
    role: str,
    actor_id: str,
) -> CourseRef:
    """Vérifie l'UE et, pour un enseignant, qu'il en est le responsable (RG6)."""
    if ref is None:
        raise CourseRefNotFoundError(f"UE {course_id} non référencée dans le Grading Service.")
    if role == "TEACHER" and ref.teacher_id != actor_id:
        raise NotCourseTeacherError("L'enseignant n'est pas responsable de cette UE.")
    return ref


def _serialize_eval(sheet: GradeSheet, eval_type: EvaluationType) -> dict[str, Any] | None:
    ev = sheet.evaluations.get(eval_type.value)
    if ev is None:
        return None
    return {
        "type": ev.eval_type.value,
        "score": str(ev.score.value) if ev.score.value is not None else None,
        "is_absent": ev.score.is_absent,
        "entered_by": ev.entered_by,
    }


class GradeEntryService:
    """Cas d'usage UC3 (saisie de note, unitaire ou en lot) et UC5 (publication d'une UE)."""

    def __init__(
        self,
        session: Session,
        sheet_repo: IGradeSheetRepository,
        scheme_repo: ISchemeRepository,
        course_ref_repo: ICourseRefRepository,
        audit_service: AuditService,
    ) -> None:
        self._session = session
        self._sheet_repo = sheet_repo
        self._scheme_repo = scheme_repo
        self._course_ref_repo = course_ref_repo
        self._audit = audit_service

    def _apply_evaluation(
        self,
        sheet: GradeSheet,
        ref: CourseRef,
        scheme: GradingScheme | None,
        eval_type: EvaluationType,
        raw_score: Decimal | int | str | None,
        is_absent: bool,
        expected_version: int,
        actor_id: str,
        role: str,
        reason: str | None = None,
    ) -> None:
        """Applique une note sur une fiche (sans commit) : saisie, calcul provisoire, sauvegarde, audit."""
        old_eval = _serialize_eval(sheet, eval_type)
        old_average = str(sheet.average) if sheet.average is not None else None

        score = Score.absent() if is_absent else Score.from_raw(raw_score, is_absent=False)
        sheet.set_evaluation(eval_type=eval_type, score=score, author=actor_id)

        if scheme is not None:
            try:
                strategy = AverageStrategyFactory.for_ue_type(scheme.ue_type)
                sheet.compute(strategy=strategy, scheme=scheme, course_credits=ref.credits)
            except DomainCalculationError:
                # Notes incomplètes : la moyenne provisoire reste inchangée
                pass

        self._sheet_repo.save(sheet, expected_version=expected_version)

        new_eval = _serialize_eval(sheet, eval_type)
        new_average = str(sheet.average) if sheet.average is not None else None
        self._audit.record(
            sheet_id=sheet.id,
            actor_id=actor_id,
            actor_role=role,
            action="EVALUATION_UPSERTED",
            old_value={"evaluation": old_eval, "average": old_average},
            new_value={"evaluation": new_eval, "average": new_average},
            reason=reason,
        )

    def enter_evaluation(
        self,
        sheet_id: UUID,
        eval_type: EvaluationType,
        raw_score: Decimal | int | str | None,
        is_absent: bool,
        expected_version: int,
        actor_id: str,
        actor_role: str,
    ) -> GradeSheet:
        role = actor_role.upper()
        if role not in {"TEACHER", "ADMIN"}:
            raise ForbiddenActionError("Seul un enseignant ou administrateur peut saisir une note.")

        sheet = self._sheet_repo.get_by_id(sheet_id)
        if sheet is None:
            raise SheetNotFoundError(f"Fiche de notes introuvable : {sheet_id}.")

        ref = check_teacher_owns_course(
            self._course_ref_repo.get(sheet.course_id), sheet.course_id, role, actor_id
        )
        scheme = self._scheme_repo.get_by_course_id(sheet.course_id)

        self._apply_evaluation(
            sheet=sheet,
            ref=ref,
            scheme=scheme,
            eval_type=eval_type,
            raw_score=raw_score,
            is_absent=is_absent,
            expected_version=expected_version,
            actor_id=actor_id,
            role=role,
        )
        self._session.commit()
        return sheet

    def enter_evaluations_bulk(
        self,
        course_id: UUID,
        academic_year: str,
        eval_type: EvaluationType,
        entries: list[BulkEntry],
        actor_id: str,
        actor_role: str,
    ) -> list[GradeSheet]:
        """Saisie en lot, tout ou rien : une seule ligne en erreur annule l'ensemble."""
        role = actor_role.upper()
        if role not in {"TEACHER", "ADMIN"}:
            raise ForbiddenActionError("Seul un enseignant ou administrateur peut saisir une note.")

        ref = check_teacher_owns_course(self._course_ref_repo.get(course_id), course_id, role, actor_id)

        student_ids = [e.student_id for e in entries]
        if len(set(student_ids)) != len(student_ids):
            raise ValueError("La saisie en lot contient un étudiant en double.")

        scheme = self._scheme_repo.get_by_course_id(course_id)
        updated: list[GradeSheet] = []
        for entry in entries:
            try:
                sheet = self._sheet_repo.get_by_student_course_year(
                    student_id=entry.student_id,
                    course_id=course_id,
                    academic_year=academic_year,
                )
                if sheet is None:
                    raise SheetNotFoundError(
                        "Aucune fiche pour cet étudiant, cette UE et cette année académique."
                    )
                self._apply_evaluation(
                    sheet=sheet,
                    ref=ref,
                    scheme=scheme,
                    eval_type=eval_type,
                    raw_score=entry.raw_score,
                    is_absent=entry.is_absent,
                    expected_version=sheet.version,
                    actor_id=actor_id,
                    role=role,
                    reason="Saisie en lot",
                )
            except Exception as exc:
                raise BulkEntryError(entry.student_id, exc) from exc
            updated.append(sheet)

        self._session.commit()
        return updated

    def publish_course_grades(
        self,
        course_id: UUID,
        academic_year: str,
        actor_id: str,
        actor_role: str,
    ) -> list[GradeSheet]:
        if actor_role.upper() != "ADMIN":
            raise ForbiddenActionError("Seul un administrateur peut publier les résultats d'une UE.")

        ref = self._course_ref_repo.get(course_id)
        if ref is None:
            raise CourseRefNotFoundError(f"UE {course_id} non référencée dans le Grading Service.")

        scheme = self._scheme_repo.get_by_course_id(course_id)
        if scheme is None:
            raise SchemeNotFoundError(f"Aucun barème défini pour l'UE {course_id}.")

        sheets = self._sheet_repo.list_filtered(
            course_id=course_id,
            academic_year=academic_year,
            limit=500,
        )
        if not sheets:
            raise PublicationConflictError("Aucune fiche trouvée pour cette UE et cette année académique.")

        open_sheets = [s for s in sheets if s.status == GradeSheetStatus.OPEN]
        if open_sheets:
            raise PublicationConflictError(
                f"Publication refusée : {len(open_sheets)} fiche(s) encore ouverte(s) (saisie non soumise)."
            )
        to_publish = [s for s in sheets if s.status == GradeSheetStatus.SUBMITTED]
        if not to_publish:
            raise PublicationConflictError(
                "Aucune fiche soumise à publier pour cette UE et cette année académique."
            )

        strategy = AverageStrategyFactory.for_ue_type(scheme.ue_type)
        now = datetime.now(timezone.utc)
        published_sheets: list[GradeSheet] = []

        for sheet in to_publish:
            prev_version = sheet.version
            old_status = sheet.status.value
            sheet.compute(strategy=strategy, scheme=scheme, course_credits=ref.credits, now=now)
            sheet.publish(actor_role=actor_role, now=now)
            self._sheet_repo.save(sheet, expected_version=prev_version)

            self._audit.record(
                sheet_id=sheet.id,
                actor_id=actor_id,
                actor_role=actor_role,
                action="SHEET_PUBLISHED",
                old_value={"status": old_status},
                new_value={
                    "status": sheet.status.value,
                    "average": str(sheet.average),
                    "ue_validated": sheet.ue_validated,
                    "credits_earned": sheet.credits_earned,
                },
            )

            base_event = {
                "occurredAt": now.isoformat(),
                "studentId": sheet.student_id,
                "courseId": str(sheet.course_id),
                "academicYear": sheet.academic_year,
            }

            self._session.add(
                OutboxEventModel(
                    topic="grade.published",
                    key=sheet.student_id,
                    payload=base_event,
                )
            )
            self._session.add(
                OutboxEventModel(
                    topic="performance.updated",
                    key=sheet.student_id,
                    payload={
                        **base_event,
                        "scoreIndicator": str(sheet.average),
                        "statusLabel": "VALIDATED" if sheet.ue_validated else "NOT_VALIDATED",
                    },
                )
            )
            published_sheets.append(sheet)

        self._session.commit()
        return published_sheets