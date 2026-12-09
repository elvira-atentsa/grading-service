from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from app.domain.states import GradeSheetStatus
from app.repositories.interfaces.course_ref_repository import ICourseRefRepository
from app.repositories.interfaces.grade_sheet_repository import IGradeSheetRepository
from app.services.audit_service import AuditService
from app.services.grade_entry_service import SheetNotFoundError, check_teacher_owns_course
from app.services.grading_scheme_service import ForbiddenActionError


class SubmissionIncompleteError(Exception):
    """Levée lorsqu'une fiche n'a pas les notes requises pour être soumise."""


class SheetWorkflowService:
    """Transitions de workflow des fiches : soumission, correction, réouverture, clôture."""

    def __init__(
        self,
        session: Session,
        sheet_repo: IGradeSheetRepository,
        course_ref_repo: ICourseRefRepository,
        audit_service: AuditService,
    ) -> None:
        self._session = session
        self._sheet_repo = sheet_repo
        self._course_ref_repo = course_ref_repo
        self._audit = audit_service

    def submit_sheet(
        self,
        sheet_id: UUID,
        actor_id: str,
        actor_role: str,
    ):
        role = actor_role.upper()
        if role not in {"TEACHER", "ADMIN"}:
            raise ForbiddenActionError("Seul un enseignant ou administrateur peut soumettre une fiche.")

        sheet = self._sheet_repo.get_by_id(sheet_id)
        if sheet is None:
            raise SheetNotFoundError(f"Fiche introuvable : {sheet_id}.")

        check_teacher_owns_course(
            self._course_ref_repo.get(sheet.course_id), sheet.course_id, role, actor_id
        )

        if not sheet.evaluations:
            raise SubmissionIncompleteError("Impossible de soumettre une fiche sans aucune évaluation.")

        prev_version = sheet.version
        old_status = sheet.status.value
        sheet.submit(actor_role=role)
        self._sheet_repo.save(sheet, expected_version=prev_version)

        self._audit.record(
            sheet_id=sheet.id,
            actor_id=actor_id,
            actor_role=role,
            action="SHEET_SUBMITTED",
            old_value={"status": old_status},
            new_value={"status": sheet.status.value},
        )
        self._session.commit()
        return sheet

    def return_for_correction(
        self,
        sheet_id: UUID,
        reason: str,
        actor_id: str,
        actor_role: str,
    ):
        if actor_role.upper() != "ADMIN":
            raise ForbiddenActionError("Seul un administrateur peut renvoyer une fiche en correction.")

        sheet = self._sheet_repo.get_by_id(sheet_id)
        if sheet is None:
            raise SheetNotFoundError(f"Fiche introuvable : {sheet_id}.")

        prev_version = sheet.version
        old_status = sheet.status.value
        sheet.return_for_correction(actor_role=actor_role)
        self._sheet_repo.save(sheet, expected_version=prev_version)

        self._audit.record(
            sheet_id=sheet.id,
            actor_id=actor_id,
            actor_role=actor_role,
            action="SHEET_RETURNED_FOR_CORRECTION",
            old_value={"status": old_status},
            new_value={"status": sheet.status.value},
            reason=reason,
        )
        self._session.commit()
        return sheet

    def reopen_sheet(
        self,
        sheet_id: UUID,
        reason: str,
        actor_id: str,
        actor_role: str,
    ):
        """Réouverture manuelle d'une fiche publiée (hors réclamation), avec motif obligatoire."""
        if actor_role.upper() != "ADMIN":
            raise ForbiddenActionError("Seul un administrateur peut rouvrir une fiche publiée.")

        sheet = self._sheet_repo.get_by_id(sheet_id)
        if sheet is None:
            raise SheetNotFoundError(f"Fiche introuvable : {sheet_id}.")

        prev_version = sheet.version
        old_status = sheet.status.value
        sheet.reopen(reason=reason, actor_role=actor_role)
        self._sheet_repo.save(sheet, expected_version=prev_version)

        self._audit.record(
            sheet_id=sheet.id,
            actor_id=actor_id,
            actor_role=actor_role,
            action="SHEET_REOPENED_MANUALLY",
            old_value={"status": old_status},
            new_value={"status": sheet.status.value},
            reason=reason,
        )
        self._session.commit()
        return sheet

    def lock_course_sheets(
        self,
        course_id: UUID,
        academic_year: str,
        actor_id: str,
        actor_role: str,
    ) -> int:
        if actor_role.upper() != "ADMIN":
            raise ForbiddenActionError("Seul un administrateur peut verrouiller des fiches.")

        sheets = self._sheet_repo.list_filtered(
            course_id=course_id,
            academic_year=academic_year,
            status=GradeSheetStatus.PUBLISHED,
            limit=500,
        )
        for sheet in sheets:
            prev_version = sheet.version
            sheet.lock(actor_role=actor_role)
            self._sheet_repo.save(sheet, expected_version=prev_version)
            self._audit.record(
                sheet_id=sheet.id,
                actor_id=actor_id,
                actor_role=actor_role,
                action="SHEET_LOCKED",
                old_value={"status": GradeSheetStatus.PUBLISHED.value},
                new_value={"status": sheet.status.value},
            )
        self._session.commit()
        return len(sheets)