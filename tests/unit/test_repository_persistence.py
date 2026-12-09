from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from app.database.base import Base
from app.database.session import create_db_engine, create_session_factory
from app.domain.entities.evaluation import EvaluationType
from app.domain.entities.grade_sheet import GradeSheet
from app.domain.value_objects import Score
from app.repositories.implementations.grade_sheet_repository import (
    OptimisticLockError,
    SqlAlchemyGradeSheetRepository,
)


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


def test_add_and_read_grade_sheet_with_cc_evaluation(db_session: Session) -> None:
    repo = SqlAlchemyGradeSheetRepository(db_session)
    course_id = uuid4()

    sheet = GradeSheet(
        student_id="stu-2026-010",
        course_id=course_id,
        academic_year="2026-2027",
    )
    sheet.set_evaluation(EvaluationType.CC, Score.from_raw("15.50"), author="prof-1")

    repo.add(sheet)
    db_session.commit()

    loaded = repo.get_by_id(sheet.id)
    assert loaded is not None
    assert loaded.student_id == "stu-2026-010"
    assert loaded.course_id == course_id
    assert loaded.version == 2
    assert "CC" in loaded.evaluations
    assert loaded.evaluations["CC"].score.value == Decimal("15.50")


def test_optimistic_lock_error_on_stale_version(db_session: Session) -> None:
    repo = SqlAlchemyGradeSheetRepository(db_session)
    sheet = GradeSheet(
        student_id="stu-2026-011",
        course_id=uuid4(),
        academic_year="2026-2027",
    )
    repo.add(sheet)
    db_session.commit()

    # Chargement concurrent par deux utilisateurs à la version 1
    user_a_sheet = repo.get_by_id(sheet.id)
    user_b_sheet = repo.get_by_id(sheet.id)
    assert user_a_sheet is not None and user_b_sheet is not None

    # Utilisateur A modifie et enregistre (passe en version 2)
    user_a_sheet.set_evaluation(EvaluationType.CC, Score.from_raw("13.00"), author="prof-a")
    repo.save(user_a_sheet, expected_version=1)
    db_session.commit()

    # Utilisateur B tente d'enregistrer avec la version obsolète 1 -> conflit
    user_b_sheet.set_evaluation(EvaluationType.CC, Score.from_raw("17.00"), author="prof-b")
    with pytest.raises(OptimisticLockError):
        repo.save(user_b_sheet, expected_version=1)