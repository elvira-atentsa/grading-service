from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from app.api import deps
from app.database.base import Base
from app.database.session import create_session_factory
from app.domain.entities.evaluation import EvaluationType
from app.domain.entities.grade_sheet import GradeSheet
from app.domain.entities.grading_scheme import GradingScheme, UEType
from app.domain.strategies.base import DomainCalculationError
from app.domain.strategies.factory import AverageStrategyFactory
from app.domain.value_objects import Score, Weight
from app.main import app

ADMIN = {"X-Actor-Id": "admin-1", "X-Actor-Role": "ADMIN"}
TEACHER = {"X-Actor-Id": "prof-1", "X-Actor-Role": "TEACHER"}
YEAR = "2026-2027"


# ----------------------------------------------------------------------------
# Règle ABS (domaine)
# ----------------------------------------------------------------------------

def _scheme(ue_type: UEType = UEType.THEORY, cc: str = "40", tp: str = "0", exam: str = "60") -> GradingScheme:
    return GradingScheme(
        course_id=uuid4(),
        ue_type=ue_type,
        cc_weight=Weight.from_raw(cc),
        tp_weight=Weight.from_raw(tp),
        exam_weight=Weight.from_raw(exam),
        pass_mark=Decimal("10.00"),
    )


def _compute(scheme: GradingScheme, **scores: Score) -> GradeSheet:
    sheet = GradeSheet(student_id="stu-x", course_id=scheme.course_id, academic_year=YEAR)
    for key, score in scores.items():
        sheet.set_evaluation(EvaluationType[key], score, author="prof-1")
    strategy = AverageStrategyFactory.for_ue_type(scheme.ue_type)
    sheet.compute(strategy=strategy, scheme=scheme, course_credits=6)
    return sheet


def test_absent_exam_counts_zero_and_ue_not_validated() -> None:
    sheet = _compute(_scheme(), CC=Score.from_raw("18.00"), EXAM=Score.absent())
    # (18 * 40 + 0 * 60) / 100 = 7.20
    assert sheet.average == Decimal("7.20")
    assert sheet.ue_validated is False
    assert sheet.credits_earned == 0


def test_absence_blocks_validation_even_with_high_average() -> None:
    sheet = _compute(_scheme(), CC=Score.absent(), EXAM=Score.from_raw("20.00"))
    # (0 * 40 + 20 * 60) / 100 = 12.00, mais le CC est ABS : UE non validée
    assert sheet.average == Decimal("12.00")
    assert sheet.ue_validated is False
    assert sheet.credits_earned == 0


def test_resit_replaces_absent_exam_and_lifts_absence() -> None:
    sheet = _compute(
        _scheme(),
        CC=Score.from_raw("10.00"),
        EXAM=Score.absent(),
        RESIT=Score.from_raw("12.00"),
    )
    # (10 * 40 + 12 * 60) / 100 = 11.20, le rattrapage remplace l'examen absent
    assert sheet.average == Decimal("11.20")
    assert sheet.ue_validated is True
    assert sheet.credits_earned == 6


def test_missing_exam_still_blocks_computation() -> None:
    with pytest.raises(DomainCalculationError):
        _compute(_scheme(), CC=Score.from_raw("12.00"))


def test_practical_ue_absent_tp_blocks_validation() -> None:
    scheme = _scheme(UEType.PRACTICAL, cc="20", tp="20", exam="60")
    sheet = _compute(scheme, CC=Score.from_raw("10.00"), TP=Score.absent(), EXAM=Score.from_raw("14.00"))
    # (10 * 20 + 0 * 20 + 14 * 60) / 100 = 10.40, mais le TP est ABS : UE non validée
    assert sheet.average == Decimal("10.40")
    assert sheet.ue_validated is False
    assert sheet.credits_earned == 0


# ----------------------------------------------------------------------------
# Publication et republication (API)
# ----------------------------------------------------------------------------

def _client() -> TestClient:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = create_session_factory(engine)

    def override():
        session = factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[deps.get_db_session] = override
    return TestClient(app)


def _course(client: TestClient) -> str:
    course_id = str(uuid4())
    r = client.put(
        f"/api/v1/grades/schemes/{course_id}",
        headers=ADMIN,
        json={"ue_type": "THEORY", "cc_weight": "40", "tp_weight": "0", "exam_weight": "60"},
    )
    assert r.status_code == 200, r.json()
    r = client.put(
        f"/api/v1/grades/course-refs/{course_id}",
        headers=ADMIN,
        json={"code": "INF4057", "title": "Archi", "credits": 6, "teacher_id": "prof-1"},
    )
    assert r.status_code == 200, r.json()
    return course_id


def _new_sheet(client: TestClient, course_id: str, student_id: str) -> str:
    r = client.post(
        "/api/v1/grades/sheets",
        headers=ADMIN,
        json={"student_id": student_id, "course_id": course_id, "academic_year": YEAR},
    )
    assert r.status_code == 201, r.json()
    return r.json()["id"]


def _enter(client: TestClient, sheet_id: str, body: dict) -> None:
    r = client.post(f"/api/v1/grades/sheets/{sheet_id}/evaluations", headers=TEACHER, json=body)
    assert r.status_code == 200, r.json()


def _submit(client: TestClient, sheet_id: str) -> None:
    r = client.post(f"/api/v1/grades/sheets/{sheet_id}/submit", headers=TEACHER)
    assert r.status_code == 200, r.json()


def _publish(client: TestClient, course_id: str):
    return client.post(
        "/api/v1/grades/publish",
        headers=ADMIN,
        json={"course_id": course_id, "academic_year": YEAR},
    )


def test_publication_succeeds_with_an_absent_student() -> None:
    client = _client()
    try:
        course_id = _course(client)
        sheet_id = _new_sheet(client, course_id, "stu-abs")
        _enter(client, sheet_id, {"eval_type": "CC", "raw_score": "18", "expected_version": 1})
        _enter(client, sheet_id, {"eval_type": "EXAM", "is_absent": True, "expected_version": 2})
        _submit(client, sheet_id)

        r = _publish(client, course_id)
        assert r.status_code == 200, r.json()
        assert r.json()[0]["average"] == "7.20"
        assert r.json()[0]["credits_earned"] == 0
    finally:
        app.dependency_overrides.clear()


def test_republish_single_corrected_sheet_after_accepted_claim() -> None:
    client = _client()
    try:
        course_id = _course(client)
        sheets = {}
        for student in ("stu-1", "stu-2"):
            sheet_id = _new_sheet(client, course_id, student)
            _enter(client, sheet_id, {"eval_type": "CC", "raw_score": "14", "expected_version": 1})
            _enter(client, sheet_id, {"eval_type": "EXAM", "raw_score": "12", "expected_version": 2})
            _submit(client, sheet_id)
            sheets[student] = sheet_id

        r = _publish(client, course_id)
        assert r.status_code == 200, r.json()
        assert len(r.json()) == 2

        # Réclamation de stu-1, acceptée : sa fiche est rouverte (version 6)
        r_claim = client.post(
            "/api/v1/grades/claims",
            headers={"X-Actor-Id": "stu-1", "X-Actor-Role": "STUDENT"},
            json={"sheet_id": sheets["stu-1"], "reason": "Erreur de report de la note d'examen."},
        )
        assert r_claim.status_code == 201, r_claim.json()
        r_decide = client.post(
            f"/api/v1/grades/claims/{r_claim.json()['id']}/decision",
            headers=ADMIN,
            json={"accepted": True, "decision_reason": "Copie vérifiée.", "reopen_reason": "Correction."},
        )
        assert r_decide.status_code == 200, r_decide.json()

        # Tant que la fiche corrigée n'est pas resoumise : publication refusée
        assert _publish(client, course_id).status_code == 409

        # Correction puis resoumission
        _enter(client, sheets["stu-1"], {"eval_type": "EXAM", "raw_score": "15", "expected_version": 6})
        _submit(client, sheets["stu-1"])

        # Seule la fiche corrigée est republiée
        r = _publish(client, course_id)
        assert r.status_code == 200, r.json()
        assert len(r.json()) == 1
        assert r.json()[0]["id"] == sheets["stu-1"]
        assert r.json()[0]["status"] == "PUBLISHED"

        # Plus rien à publier : refus
        assert _publish(client, course_id).status_code == 409
    finally:
        app.dependency_overrides.clear()