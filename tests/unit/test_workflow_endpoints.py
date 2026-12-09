from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from app.api import deps
from app.database.base import Base
from app.database.session import create_session_factory
from app.main import app

ADMIN = {"X-Actor-Id": "admin-1", "X-Actor-Role": "ADMIN"}
OWNER = {"X-Actor-Id": "prof-1", "X-Actor-Role": "TEACHER"}
OTHER = {"X-Actor-Id": "prof-2", "X-Actor-Role": "TEACHER"}
STU1 = {"X-Actor-Id": "stu-1", "X-Actor-Role": "STUDENT"}
YEAR = "2026-2027"
BASE = "/api/v1/grades"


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
        f"{BASE}/schemes/{course_id}",
        headers=ADMIN,
        json={"ue_type": "THEORY", "cc_weight": "40", "tp_weight": "0", "exam_weight": "60"},
    )
    assert r.status_code == 200, r.json()
    r = client.put(
        f"{BASE}/course-refs/{course_id}",
        headers=ADMIN,
        json={"code": "INF4057", "title": "Archi", "credits": 6, "teacher_id": "prof-1"},
    )
    assert r.status_code == 200, r.json()
    return course_id


def _submitted_sheet(client: TestClient, course_id: str, student_id: str) -> str:
    r = client.post(
        f"{BASE}/sheets",
        headers=ADMIN,
        json={"student_id": student_id, "course_id": course_id, "academic_year": YEAR},
    )
    assert r.status_code == 201, r.json()
    sheet_id = r.json()["id"]
    url = f"{BASE}/sheets/{sheet_id}/evaluations"
    assert client.post(url, headers=OWNER, json={"eval_type": "CC", "raw_score": "14", "expected_version": 1}).status_code == 200
    assert client.post(url, headers=OWNER, json={"eval_type": "EXAM", "raw_score": "12", "expected_version": 2}).status_code == 200
    assert client.post(f"{BASE}/sheets/{sheet_id}/submit", headers=OWNER).status_code == 200
    return sheet_id


def _published_course(client: TestClient) -> tuple[str, dict[str, str]]:
    course_id = _course(client)
    sheets = {s: _submitted_sheet(client, course_id, s) for s in ("stu-1", "stu-2")}
    r = client.post(f"{BASE}/publish", headers=ADMIN, json={"course_id": course_id, "academic_year": YEAR})
    assert r.status_code == 200, r.json()
    return course_id, sheets


def test_return_for_correction_flow() -> None:
    client = _client()
    try:
        course_id = _course(client)
        sheet_id = _submitted_sheet(client, course_id, "stu-1")
        url = f"{BASE}/sheets/{sheet_id}/return-for-correction"

        assert client.post(url, headers=OWNER, json={"reason": "Erreur de saisie"}).status_code == 403

        r = client.post(url, headers=ADMIN, json={"reason": "Erreur de saisie"})
        assert r.status_code == 200, r.json()
        assert r.json()["status"] == "OPEN"

        # La fiche est rouverte (version 5) : l'enseignant peut corriger
        r = client.post(
            f"{BASE}/sheets/{sheet_id}/evaluations",
            headers=OWNER,
            json={"eval_type": "EXAM", "raw_score": "15", "expected_version": 5},
        )
        assert r.status_code == 200, r.json()

        # Déjà ouverte : renvoi impossible
        assert client.post(url, headers=ADMIN, json={"reason": "Encore"}).status_code == 409
    finally:
        app.dependency_overrides.clear()


def test_manual_reopen_requires_admin_and_reason() -> None:
    client = _client()
    try:
        _, sheets = _published_course(client)
        url = f"{BASE}/sheets/{sheets['stu-1']}/reopen"

        assert client.post(url, headers=OWNER, json={"reason": "Motif valable"}).status_code == 403
        assert client.post(url, headers=ADMIN, json={"reason": "ab"}).status_code == 422

        r = client.post(url, headers=ADMIN, json={"reason": "Erreur de barème détectée"})
        assert r.status_code == 200, r.json()
        assert r.json()["status"] == "OPEN"

        audit = client.get(f"{BASE}/sheets/{sheets['stu-1']}/audit", headers=ADMIN).json()
        assert any(
            e["action"] == "SHEET_REOPENED_MANUALLY" and e["reason"] == "Erreur de barème détectée"
            for e in audit
        )

        # Déjà ouverte : nouvelle réouverture impossible
        assert client.post(url, headers=ADMIN, json={"reason": "Encore une fois"}).status_code == 409
    finally:
        app.dependency_overrides.clear()


def test_lock_course_freezes_published_sheets() -> None:
    client = _client()
    try:
        course_id, sheets = _published_course(client)
        body = {"course_id": course_id, "academic_year": YEAR}

        assert client.post(f"{BASE}/lock", headers=OWNER, json=body).status_code == 403

        r = client.post(f"{BASE}/lock", headers=ADMIN, json=body)
        assert r.status_code == 200, r.json()
        assert r.json()["locked"] == 2

        # Plus rien à verrouiller
        assert client.post(f"{BASE}/lock", headers=ADMIN, json=body).status_code == 409

        # L'étudiant voit toujours sa fiche verrouillée, mais ne peut plus réclamer
        detail = client.get(f"{BASE}/sheets/{sheets['stu-1']}", headers=STU1)
        assert detail.status_code == 200, detail.json()
        assert detail.json()["status"] == "LOCKED"
        r = client.post(
            f"{BASE}/claims",
            headers=STU1,
            json={"sheet_id": sheets["stu-1"], "reason": "Erreur de report de la note."},
        )
        assert r.status_code == 409
    finally:
        app.dependency_overrides.clear()


def test_teacher_opinion_and_closed_claim_rules() -> None:
    client = _client()
    try:
        _, sheets = _published_course(client)
        r = client.post(
            f"{BASE}/claims",
            headers=STU1,
            json={"sheet_id": sheets["stu-1"], "reason": "Erreur de report de la note."},
        )
        assert r.status_code == 201, r.json()
        claim_id = r.json()["id"]
        url = f"{BASE}/claims/{claim_id}/opinion"
        body = {"opinion": "La copie confirme la note attribuée."}

        assert client.post(url, headers=OTHER, json=body).status_code == 403
        assert client.post(url, headers=STU1, json=body).status_code == 403

        r = client.post(url, headers=OWNER, json=body)
        assert r.status_code == 200, r.json()
        assert r.json()["status"] == "IN_REVIEW"
        assert r.json()["teacher_opinion"] == "La copie confirme la note attribuée."

        r = client.post(
            f"{BASE}/claims/{claim_id}/decision",
            headers=ADMIN,
            json={"accepted": False, "decision_reason": "Note confirmée après vérification."},
        )
        assert r.status_code == 200, r.json()
        assert r.json()["status"] == "REJECTED"

        # Réclamation clôturée : plus d'avis possible
        assert client.post(url, headers=OWNER, json=body).status_code == 409

        # Le rejet est tracé dans l'audit
        audit = client.get(f"{BASE}/sheets/{sheets['stu-1']}/audit", headers=ADMIN).json()
        actions = [e["action"] for e in audit]
        assert "CLAIM_SUBMITTED" in actions
        assert "CLAIM_REJECTED" in actions
    finally:
        app.dependency_overrides.clear()