from __future__ import annotations

import os
from collections.abc import Generator
from dataclasses import dataclass

from fastapi import Header, HTTPException
from sqlalchemy.orm import Session, sessionmaker

from app.database.session import create_db_engine, create_session_factory
from app.repositories.implementations.grade_sheet_repository import SqlAlchemyGradeSheetRepository
from app.repositories.implementations.scheme_repository import SqlAlchemySchemeRepository
from app.services.audit_service import AuditService
from app.services.claim_service import ClaimService
from app.services.grade_entry_service import GradeEntryService
from app.services.grading_scheme_service import GradingSchemeService
from app.services.sheet_workflow_service import SheetWorkflowService
from app.services.transcript_service import TranscriptService
from app.repositories.implementations.course_ref_repository import SqlAlchemyCourseRefRepository

_SESSION_FACTORY: sessionmaker[Session] | None = None


def _get_session_factory() -> sessionmaker[Session]:
    global _SESSION_FACTORY
    if _SESSION_FACTORY is None:
        url = os.getenv("DATABASE_URL", "sqlite:///./grade_dev.db")
        engine = create_db_engine(url)
        _SESSION_FACTORY = create_session_factory(engine)
    return _SESSION_FACTORY


@dataclass(frozen=True)
class ActorContext:
    actor_id: str
    actor_role: str


VALID_ROLES = {"ADMIN", "TEACHER", "STUDENT"}


def get_actor(
    x_actor_id: str | None = Header(default=None),
    x_actor_role: str | None = Header(default=None),
) -> ActorContext:
    if not x_actor_id or not x_actor_role:
        raise HTTPException(
            status_code=401,
            detail="Identité de l'acteur manquante (en-têtes X-Actor-Id et X-Actor-Role).",
        )
    role = x_actor_role.upper()
    if role not in VALID_ROLES:
        raise HTTPException(status_code=403, detail=f"Rôle inconnu : {x_actor_role}.")
    return ActorContext(actor_id=x_actor_id, actor_role=role)


def get_db_session() -> Generator[Session, None, None]:
    session_factory = _get_session_factory()
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


@dataclass
class ServiceContainer:
    session: Session
    sheet_repo: SqlAlchemyGradeSheetRepository
    scheme_repo: SqlAlchemySchemeRepository
    course_ref_repo: SqlAlchemyCourseRefRepository
    audit_service: AuditService
    scheme_service: GradingSchemeService
    entry_service: GradeEntryService
    workflow_service: SheetWorkflowService
    claim_service: ClaimService
    transcript_service: TranscriptService


def get_services(session: Session) -> ServiceContainer:
    sheet_repo = SqlAlchemyGradeSheetRepository(session)
    scheme_repo = SqlAlchemySchemeRepository(session)
    course_ref_repo = SqlAlchemyCourseRefRepository(session)
    audit_service = AuditService(session)
    return ServiceContainer(
        session=session,
        sheet_repo=sheet_repo,
        scheme_repo=scheme_repo,
        course_ref_repo=course_ref_repo,
        audit_service=audit_service,
        scheme_service=GradingSchemeService(session, scheme_repo, sheet_repo),
        entry_service=GradeEntryService(session, sheet_repo, scheme_repo, course_ref_repo, audit_service),
        workflow_service=SheetWorkflowService(session, sheet_repo, course_ref_repo, audit_service),
        claim_service=ClaimService(session, sheet_repo, audit_service),
        transcript_service=TranscriptService(session, sheet_repo),
    )