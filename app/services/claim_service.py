from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.entities.claim import Claim, ClaimStatus
from app.domain.states import GradeSheetStatus
from app.models.grading_models import ClaimModel, CourseRefModel, GradeSheetModel
from app.repositories.interfaces.grade_sheet_repository import IGradeSheetRepository
from app.services.audit_service import AuditService
from app.services.grade_entry_service import NotCourseTeacherError, SheetNotFoundError
from app.services.grading_scheme_service import ForbiddenActionError


class ClaimNotEligibleError(Exception):
    """Levée si la fiche n'est pas publiée ou si l'étudiant n'est pas propriétaire."""


class ClaimNotFoundError(Exception):
    """Levée si la réclamation est introuvable."""


def _claim_to_domain(model: ClaimModel) -> Claim:
    return Claim(
        id=model.id,
        sheet_id=model.sheet_id,
        student_id=model.student_id,
        reason=model.reason,
        status=model.status,
        teacher_opinion=model.teacher_opinion,
        decision_reason=model.decision_reason,
        decided_by=model.decided_by,
        created_at=model.created_at,
        decided_at=model.decided_at,
    )


class ClaimService:
    """Gestion des réclamations étudiantes et réouverture de fiche si acceptée."""

    def __init__(
        self,
        session: Session,
        sheet_repo: IGradeSheetRepository,
        audit_service: AuditService,
    ) -> None:
        self._session = session
        self._sheet_repo = sheet_repo
        self._audit = audit_service

    def create_claim(self, sheet_id: UUID, actor_id: str, actor_role: str, reason: str) -> Claim:
        if actor_role.upper() != "STUDENT":
            raise ForbiddenActionError("Seul un étudiant peut déposer une réclamation.")

        sheet = self._sheet_repo.get_by_id(sheet_id)
        if sheet is None:
            raise SheetNotFoundError(f"Fiche introuvable : {sheet_id}.")
        if sheet.student_id != actor_id:
            raise ForbiddenActionError("L'étudiant ne peut déposer une réclamation que sur sa propre fiche.")
        if sheet.status != GradeSheetStatus.PUBLISHED:
            raise ClaimNotEligibleError("Une réclamation n'est possible que sur une fiche publiée.")

        claim = Claim(sheet_id=sheet_id, student_id=actor_id, reason=reason.strip())
        self._session.add(
            ClaimModel(
                id=claim.id,
                sheet_id=claim.sheet_id,
                student_id=claim.student_id,
                reason=claim.reason,
                status=claim.status,
                created_at=claim.created_at,
            )
        )
        self._audit.record(
            sheet_id=sheet_id,
            actor_id=actor_id,
            actor_role=actor_role,
            action="CLAIM_SUBMITTED",
            new_value={"claim_id": str(claim.id)},
            reason=claim.reason,
        )
        self._session.commit()
        return claim

    def list_claims(
        self,
        actor_id: str,
        actor_role: str,
        status: ClaimStatus | None = None,
        sheet_id: UUID | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Claim]:
        role = actor_role.upper()
        stmt = select(ClaimModel)
        if role == "STUDENT":
            stmt = stmt.where(ClaimModel.student_id == actor_id)
        elif role == "TEACHER":
            stmt = (
                stmt.join(GradeSheetModel, GradeSheetModel.id == ClaimModel.sheet_id)
                .join(CourseRefModel, CourseRefModel.course_id == GradeSheetModel.course_id)
                .where(CourseRefModel.teacher_id == actor_id)
            )
        elif role != "ADMIN":
            raise ForbiddenActionError("Rôle non autorisé à consulter les réclamations.")

        if status is not None:
            stmt = stmt.where(ClaimModel.status == status)
        if sheet_id is not None:
            stmt = stmt.where(ClaimModel.sheet_id == sheet_id)

        stmt = stmt.order_by(ClaimModel.created_at.desc()).limit(limit).offset(offset)
        return [_claim_to_domain(m) for m in self._session.scalars(stmt).all()]

    def add_teacher_opinion(
        self,
        claim_id: UUID,
        opinion: str,
        actor_id: str,
        actor_role: str,
    ) -> Claim:
        role = actor_role.upper()
        if role not in {"TEACHER", "ADMIN"}:
            raise ForbiddenActionError("Seul un enseignant ou administrateur peut donner un avis.")

        model = self._session.scalar(select(ClaimModel).where(ClaimModel.id == claim_id))
        if model is None:
            raise ClaimNotFoundError(f"Réclamation introuvable : {claim_id}.")

        if role == "TEACHER":
            owned_course = self._session.scalar(
                select(CourseRefModel.course_id)
                .join(GradeSheetModel, GradeSheetModel.course_id == CourseRefModel.course_id)
                .where(
                    GradeSheetModel.id == model.sheet_id,
                    CourseRefModel.teacher_id == actor_id,
                )
            )
            if owned_course is None:
                raise NotCourseTeacherError(
                    "L'enseignant n'est pas responsable de l'UE concernée par cette réclamation."
                )

        domain_claim = _claim_to_domain(model)
        domain_claim.add_opinion(opinion)

        model.teacher_opinion = domain_claim.teacher_opinion
        model.status = domain_claim.status
        self._audit.record(
            sheet_id=domain_claim.sheet_id,
            actor_id=actor_id,
            actor_role=actor_role,
            action="CLAIM_OPINION_ADDED",
            new_value={"claim_id": str(domain_claim.id), "status": domain_claim.status.value},
        )
        self._session.commit()
        return domain_claim

    def decide_claim(
        self,
        claim_id: UUID,
        accepted: bool,
        decision_reason: str,
        actor_id: str,
        actor_role: str,
        reopen_reason: str | None = None,
    ) -> Claim:
        if actor_role.upper() != "ADMIN":
            raise ForbiddenActionError("Seul un administrateur peut trancher une réclamation.")

        model = self._session.scalar(select(ClaimModel).where(ClaimModel.id == claim_id))
        if model is None:
            raise ClaimNotFoundError(f"Réclamation introuvable : {claim_id}.")

        domain_claim = _claim_to_domain(model)
        if accepted:
            domain_claim.accept(decided_by=actor_id, decision_reason=decision_reason)
            sheet = self._sheet_repo.get_by_id(domain_claim.sheet_id)
            if sheet is None:
                raise SheetNotFoundError(f"Fiche introuvable : {domain_claim.sheet_id}.")
            prev_version = sheet.version
            reason_text = reopen_reason or decision_reason
            sheet.reopen(reason=reason_text, actor_role=actor_role)
            self._sheet_repo.save(sheet, expected_version=prev_version)
            self._audit.record(
                sheet_id=sheet.id,
                actor_id=actor_id,
                actor_role=actor_role,
                action="SHEET_REOPENED_AFTER_CLAIM",
                old_value={"status": GradeSheetStatus.PUBLISHED.value},
                new_value={"status": sheet.status.value},
                reason=reason_text,
            )
        else:
            domain_claim.reject(decided_by=actor_id, decision_reason=decision_reason)
            self._audit.record(
                sheet_id=domain_claim.sheet_id,
                actor_id=actor_id,
                actor_role=actor_role,
                action="CLAIM_REJECTED",
                new_value={"claim_id": str(domain_claim.id)},
                reason=decision_reason,
            )

        model.status = domain_claim.status
        model.decision_reason = domain_claim.decision_reason
        model.decided_by = domain_claim.decided_by
        model.decided_at = domain_claim.decided_at
        self._session.commit()
        return domain_claim