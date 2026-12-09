from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.base import Base
from app.database.session import create_db_engine, create_session_factory
from app.domain.entities.evaluation import EvaluationType
from app.domain.entities.grade_sheet import GradeSheet
from app.domain.entities.grading_scheme import UEType
from app.domain.states import GradeSheetStatus
from app.domain.value_objects import Score
from app.models.grading_models import GradeAuditLogModel
from app.repositories.implementations.course_ref_repository import SqlAlchemyCourseRefRepository
from app.repositories.implementations.grade_sheet_repository import SqlAlchemyGradeSheetRepository
from app.repositories.implementations.scheme_repository import SqlAlchemySchemeRepository
from app.repositories.interfaces.course_ref_repository import CourseRef
from app.services.audit_service import AuditService
from app.services.claim_service import ClaimService
from app.services.grade_entry_service import GradeEntryService
from app.services.grading_scheme_service import ForbiddenActionError, GradingSchemeService
from app.services.transcript_service import TranscriptService


@pytest.fixture
def db_session() -> Session:
    engine = create_db_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session_factory = create_session_factory(engine)
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


def test_claim_accepted_reopens_sheet_and_transcript_aggregates_credits(db_session: Session) -> None:
    sheet_repo = SqlAlchemyGradeSheetRepository(db_session)
    scheme_repo = SqlAlchemySchemeRepository(db_session)
    course_ref_repo = SqlAlchemyCourseRefRepository(db_session)
    audit_service = AuditService(db_session)

    scheme_service = GradingSchemeService(db_session, scheme_repo, sheet_repo)
    entry_service = GradeEntryService(db_session, sheet_repo, scheme_repo, course_ref_repo, audit_service)
    claim_service = ClaimService(db_session, sheet_repo, audit_service)
    transcript_service = TranscriptService(db_session, sheet_repo)

    course_id = uuid4()
    student_id = "stu-2026-200"
    academic_year = "2026-2027"

    course_ref_repo.upsert(
        CourseRef(course_id=course_id, code="INF4057", title="Architecture", credits=6, teacher_id="teacher-1")
    )
    db_session.commit()

    scheme_service.upsert_scheme(
        course_id=course_id,
        ue_type=UEType.THEORY,
        cc_weight_raw="40",
        tp_weight_raw="0",
        exam_weight_raw="60",
        pass_mark=Decimal("10.00"),
        actor_role="ADMIN",
    )

    sheet = GradeSheet(
        student_id=student_id,
        course_id=course_id,
        academic_year=academic_year,
    )
    sheet.set_evaluation(EvaluationType.CC, Score.from_raw("14.00"), author="teacher-1")
    sheet.set_evaluation(EvaluationType.EXAM, Score.from_raw("12.00"), author="teacher-1")
    sheet.submit(actor_role="TEACHER")
    sheet_repo.add(sheet)
    db_session.commit()

    entry_service.publish_course_grades(
        course_id=course_id,
        academic_year=academic_year,
        actor_id="admin-1",
        actor_role="ADMIN",
    )

    # 1. Relevé de notes avant réouverture : 6 crédits acquis
    transcript = transcript_service.generate_transcript(
        student_id=student_id,
        academic_year=academic_year,
    )
    assert transcript.total_credits == 6
    assert len(transcript.content["courses"]) == 1

    # 2. Réclamation déposée par l'étudiant propriétaire puis acceptée par l'admin
    claim = claim_service.create_claim(
        sheet_id=sheet.id,
        actor_id=student_id,
        actor_role="STUDENT",
        reason="Erreur de report de note d'examen.",
    )
    decided = claim_service.decide_claim(
        claim_id=claim.id,
        accepted=True,
        decision_reason="Réclamation fondée après vérification.",
        actor_id="admin-1",
        actor_role="ADMIN",
        reopen_reason="Réouverture suite à réclamation acceptée.",
    )
    assert decided.status.value == "ACCEPTED"

    reopened_sheet = sheet_repo.get_by_id(sheet.id)
    assert reopened_sheet is not None
    assert reopened_sheet.status == GradeSheetStatus.OPEN

    reopen_audits = db_session.scalars(
        select(GradeAuditLogModel).where(
            GradeAuditLogModel.sheet_id == sheet.id,
            GradeAuditLogModel.action == "SHEET_REOPENED_AFTER_CLAIM",
        )
    ).all()
    assert len(reopen_audits) == 1


def test_claim_is_refused_for_non_student_or_other_student(db_session: Session) -> None:
    sheet_repo = SqlAlchemyGradeSheetRepository(db_session)
    scheme_repo = SqlAlchemySchemeRepository(db_session)
    course_ref_repo = SqlAlchemyCourseRefRepository(db_session)
    audit_service = AuditService(db_session)

    scheme_service = GradingSchemeService(db_session, scheme_repo, sheet_repo)
    entry_service = GradeEntryService(db_session, sheet_repo, scheme_repo, course_ref_repo, audit_service)
    claim_service = ClaimService(db_session, sheet_repo, audit_service)

    course_id = uuid4()
    course_ref_repo.upsert(
        CourseRef(course_id=course_id, code="INF4057", title="Architecture", credits=6, teacher_id="teacher-1")
    )
    db_session.commit()

    scheme_service.upsert_scheme(
        course_id=course_id,
        ue_type=UEType.THEORY,
        cc_weight_raw="40",
        tp_weight_raw="0",
        exam_weight_raw="60",
        actor_role="ADMIN",
    )

    sheet = GradeSheet(student_id="stu-owner", course_id=course_id, academic_year="2026-2027")
    sheet.set_evaluation(EvaluationType.CC, Score.from_raw("14.00"), author="teacher-1")
    sheet.set_evaluation(EvaluationType.EXAM, Score.from_raw("12.00"), author="teacher-1")
    sheet.submit(actor_role="TEACHER")
    sheet_repo.add(sheet)
    db_session.commit()

    entry_service.publish_course_grades(
        course_id=course_id,
        academic_year="2026-2027",
        actor_id="admin-1",
        actor_role="ADMIN",
    )

    with pytest.raises(ForbiddenActionError):
        claim_service.create_claim(
            sheet_id=sheet.id, actor_id="teacher-1", actor_role="TEACHER", reason="Tentative non autorisée."
        )
    with pytest.raises(ForbiddenActionError):
        claim_service.create_claim(
            sheet_id=sheet.id, actor_id="stu-other", actor_role="STUDENT", reason="Fiche d'un autre étudiant."
        )