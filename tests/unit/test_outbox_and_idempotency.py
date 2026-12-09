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
from app.domain.value_objects import Score
from app.models.grading_models import OutboxEventModel
from app.repositories.implementations.course_ref_repository import SqlAlchemyCourseRefRepository
from app.repositories.implementations.grade_sheet_repository import SqlAlchemyGradeSheetRepository
from app.repositories.implementations.scheme_repository import SqlAlchemySchemeRepository
from app.repositories.interfaces.course_ref_repository import CourseRef
from app.services.audit_service import AuditService
from app.services.grade_entry_service import GradeEntryService
from app.services.grading_scheme_service import GradingSchemeService
from app.services.outbox_service import OutboxRelayService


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


def test_outbox_relay_publishes_pending_events_and_enforces_idempotency(db_session: Session) -> None:
    sheet_repo = SqlAlchemyGradeSheetRepository(db_session)
    scheme_repo = SqlAlchemySchemeRepository(db_session)
    course_ref_repo = SqlAlchemyCourseRefRepository(db_session)
    audit_service = AuditService(db_session)
    scheme_service = GradingSchemeService(db_session, scheme_repo, sheet_repo)
    entry_service = GradeEntryService(db_session, sheet_repo, scheme_repo, course_ref_repo, audit_service)
    relay = OutboxRelayService(db_session)

    course_id = uuid4()
    course_ref_repo.upsert(
        CourseRef(course_id=course_id, code="INF4057", title="Architecture", credits=6, teacher_id="prof-1")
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
        student_id="stu-outbox-1",
        course_id=course_id,
        academic_year="2026-2027",
    )
    sheet.set_evaluation(EvaluationType.CC, Score.from_raw("15.00"), author="prof-1")
    sheet.set_evaluation(EvaluationType.EXAM, Score.from_raw("15.00"), author="prof-1")
    sheet.submit(actor_role="TEACHER")
    sheet_repo.add(sheet)
    db_session.commit()

    entry_service.publish_course_grades(
        course_id=course_id,
        academic_year="2026-2027",
        actor_id="admin-1",
        actor_role="ADMIN",
    )

    published_topics: list[str] = []
    summary = relay.dispatch_pending(
        publisher=lambda ev: published_topics.append(ev.topic)
    )
    assert summary.published >= 1
    assert len(published_topics) == summary.published

    outbox_rows = db_session.scalars(select(OutboxEventModel)).all()
    assert all(row.sent_at is not None for row in outbox_rows)

    # Un second passage ne doit rien republier
    second_summary = relay.dispatch_pending(
        publisher=lambda ev: published_topics.append(ev.topic)
    )
    assert second_summary.processed == 0

    # Vérification d'idempotence sur un événement entrant
    executions: list[dict] = []
    ext_event_id = "evt-course-sync-001"

    first_run = relay.handle_incoming_event(
        event_id=ext_event_id,
        payload={"course_id": str(course_id)},
        handler=lambda p: executions.append(p),
    )
    second_run = relay.handle_incoming_event(
        event_id=ext_event_id,
        payload={"course_id": str(course_id)},
        handler=lambda p: executions.append(p),
    )

    assert first_run is True
    assert second_run is False
    assert len(executions) == 1