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
from app.models.grading_models import GradeAuditLogModel, OutboxEventModel
from app.repositories.implementations.course_ref_repository import SqlAlchemyCourseRefRepository
from app.repositories.implementations.grade_sheet_repository import SqlAlchemyGradeSheetRepository
from app.repositories.implementations.scheme_repository import SqlAlchemySchemeRepository
from app.repositories.interfaces.course_ref_repository import CourseRef
from app.services.audit_service import AuditService
from app.services.grade_entry_service import GradeEntryService
from app.services.grading_scheme_service import GradingSchemeService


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


def test_upsert_scheme_and_enter_evaluation_records_audit(db_session: Session) -> None:
    sheet_repo = SqlAlchemyGradeSheetRepository(db_session)
    scheme_repo = SqlAlchemySchemeRepository(db_session)
    course_ref_repo = SqlAlchemyCourseRefRepository(db_session)
    audit_service = AuditService(db_session)

    scheme_service = GradingSchemeService(db_session, scheme_repo, sheet_repo)
    entry_service = GradeEntryService(db_session, sheet_repo, scheme_repo, course_ref_repo, audit_service)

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

    sheet = GradeSheet(
        student_id="stu-2026-101",
        course_id=course_id,
        academic_year="2026-2027",
    )
    sheet_repo.add(sheet)
    db_session.commit()

    updated_sheet = entry_service.enter_evaluation(
        sheet_id=sheet.id,
        eval_type=EvaluationType.CC,
        raw_score="15.00",
        is_absent=False,
        expected_version=1,
        actor_id="teacher-1",
        actor_role="TEACHER",
    )

    assert updated_sheet.version == 2
    assert updated_sheet.evaluations["CC"].score.value == Decimal("15.00")

    audit_rows = db_session.scalars(
        select(GradeAuditLogModel).where(GradeAuditLogModel.sheet_id == sheet.id)
    ).all()
    assert len(audit_rows) == 1
    assert audit_rows[0].action == "EVALUATION_UPSERTED"
    assert audit_rows[0].actor_id == "teacher-1"


def test_publish_course_grades_updates_status_and_writes_outbox_events(db_session: Session) -> None:
    sheet_repo = SqlAlchemyGradeSheetRepository(db_session)
    scheme_repo = SqlAlchemySchemeRepository(db_session)
    course_ref_repo = SqlAlchemyCourseRefRepository(db_session)
    audit_service = AuditService(db_session)

    scheme_service = GradingSchemeService(db_session, scheme_repo, sheet_repo)
    entry_service = GradeEntryService(db_session, sheet_repo, scheme_repo, course_ref_repo, audit_service)

    course_id = uuid4()
    course_ref_repo.upsert(
        CourseRef(course_id=course_id, code="INF4057", title="Architecture", credits=5, teacher_id="teacher-1")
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
        student_id="stu-2026-102",
        course_id=course_id,
        academic_year="2026-2027",
    )
    sheet.set_evaluation(EvaluationType.CC, Score.from_raw("12.00"), author="teacher-1")
    sheet.set_evaluation(EvaluationType.EXAM, Score.from_raw("14.00"), author="teacher-1")
    sheet.submit(actor_role="TEACHER")
    sheet_repo.add(sheet)
    db_session.commit()

    published = entry_service.publish_course_grades(
        course_id=course_id,
        academic_year="2026-2027",
        actor_id="admin-1",
        actor_role="ADMIN",
    )

    assert len(published) == 1
    assert published[0].status == GradeSheetStatus.PUBLISHED
    # (12 * 40 + 14 * 60) / 100 = 13.20
    assert published[0].average == Decimal("13.20")
    assert published[0].ue_validated is True
    assert published[0].credits_earned == 5

    outbox_events = db_session.scalars(select(OutboxEventModel)).all()
    topics = {ev.topic for ev in outbox_events}
    assert "grade.published" in topics
    assert "performance.updated" in topics