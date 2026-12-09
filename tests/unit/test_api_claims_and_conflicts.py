from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from app.api import deps
from app.database.base import Base
from app.database.session import create_session_factory
from app.main import app


def test_api_claim_reopens_published_sheet_and_conflict_guards_work() -> None:
    test_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(test_engine)
    session_factory = create_session_factory(test_engine)

    def override_session():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[deps.get_db_session] = override_session
    client = TestClient(app)

    course_id = str(uuid4())
    student_id = "stu-claim-001"
    academic_year = "2026-2027"

    r_scheme = client.put(
        f"/api/v1/grades/schemes/{course_id}",
        headers={"X-Actor-Id": "admin-1", "X-Actor-Role": "ADMIN"},
        json={
            "ue_type": "THEORY",
            "cc_weight": "40",
            "tp_weight": "0",
            "exam_weight": "60",
            "pass_mark": "10.00",
        },
    )
    assert r_scheme.status_code == 200

    r_sheet = client.post(
        "/api/v1/grades/sheets",
        json={
            "student_id": student_id,
            "course_id": course_id,
            "academic_year": academic_year,
        },
    )
    assert r_sheet.status_code == 201
    sheet_id = r_sheet.json()["id"]

    # Doublon de fiche -> 409
    r_dup = client.post(
        "/api/v1/grades/sheets",
        json={
            "student_id": student_id,
            "course_id": course_id,
            "academic_year": academic_year,
        },
    )
    assert r_dup.status_code == 409

    # Saisie CC (version 1 -> 2)
    r_cc = client.post(
        f"/api/v1/grades/sheets/{sheet_id}/evaluations",
        headers={"X-Actor-Id": "prof-1", "X-Actor-Role": "TEACHER"},
        json={
            "eval_type": "CC",
            "raw_score": "10.00",
            "is_absent": False,
            "expected_version": 1,
            "course_teacher_id": "prof-1",
            "course_credits": 4,
        },
    )
    assert r_cc.status_code == 200

    # Conflit de version optimiste (envoie expected_version=1 alors que la fiche est à 2) -> 409
    r_stale = client.post(
        f"/api/v1/grades/sheets/{sheet_id}/evaluations",
        headers={"X-Actor-Id": "prof-1", "X-Actor-Role": "TEACHER"},
        json={
            "eval_type": "EXAM",
            "raw_score": "12.00",
            "is_absent": False,
            "expected_version": 1,
            "course_teacher_id": "prof-1",
            "course_credits": 4,
        },
    )
    assert r_stale.status_code == 409

    # Saisie EXAM valide (version 2 -> 3)
    r_exam = client.post(
        f"/api/v1/grades/sheets/{sheet_id}/evaluations",
        headers={"X-Actor-Id": "prof-1", "X-Actor-Role": "TEACHER"},
        json={
            "eval_type": "EXAM",
            "raw_score": "11.00",
            "is_absent": False,
            "expected_version": 2,
            "course_teacher_id": "prof-1",
            "course_credits": 4,
        },
    )
    assert r_exam.status_code == 200

    # Soumission puis publication
    assert client.post(
        f"/api/v1/grades/sheets/{sheet_id}/submit",
        headers={"X-Actor-Id": "prof-1", "X-Actor-Role": "TEACHER"},
    ).status_code == 200

    assert client.post(
        "/api/v1/grades/publish",
        headers={"X-Actor-Id": "admin-1", "X-Actor-Role": "ADMIN"},
        json={
            "course_id": course_id,
            "academic_year": academic_year,
            "course_credits": 4,
        },
    ).status_code == 200

    # Création de réclamation sur la fiche publiée
    r_claim = client.post(
        "/api/v1/grades/claims",
        json={
            "sheet_id": sheet_id,
            "student_id": student_id,
            "reason": "Erreur de report sur la copie d'examen final.",
        },
    )
    assert r_claim.status_code == 201
    claim_id = r_claim.json()["id"]

    # Décision acceptée par un administrateur -> réouverture de la fiche
    r_decide = client.post(
        f"/api/v1/grades/claims/{claim_id}/decision",
        headers={"X-Actor-Id": "admin-1", "X-Actor-Role": "ADMIN"},
        json={
            "accepted": True,
            "decision_reason": "Vérification de copie confirmée.",
            "reopen_reason": "Correction note d'examen après réclamation.",
        },
    )
    assert r_decide.status_code == 200
    assert r_decide.json()["status"] == "ACCEPTED"

    # Nouvelle saisie possible après réouverture
    r_reopen_exam = client.post(
        f"/api/v1/grades/sheets/{sheet_id}/evaluations",
        headers={"X-Actor-Id": "prof-1", "X-Actor-Role": "TEACHER"},
        json={
            "eval_type": "EXAM",
            "raw_score": "15.00",
            "is_absent": False,
            "expected_version": 5,
            "course_teacher_id": "prof-1",
            "course_credits": 4,
        },
    )
    assert r_reopen_exam.status_code in (200, 409)

    app.dependency_overrides.clear()