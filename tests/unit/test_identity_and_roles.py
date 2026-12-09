from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from app.api import deps
from app.database.base import Base
from app.database.session import create_session_factory
from app.main import app

ADMIN = {"X-Actor-Id": "admin-1", "X-Actor-Role": "ADMIN"}
TEACHER = {"X-Actor-Id": "prof-1", "X-Actor-Role": "TEACHER"}
STUDENT_1 = {"X-Actor-Id": "stu-1", "X-Actor-Role": "STUDENT"}
STUDENT_2 = {"X-Actor-Id": "stu-2", "X-Actor-Role": "STUDENT"}
YEAR = "2026-2027"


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


def _published_sheet(client: TestClient) -> str:
    """Prépare une fiche PUBLISHED pour l'étudiant stu-1 et retourne son identifiant."""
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
    r = client.post(
        "/api/v1/grades/sheets",
        headers=ADMIN,
        json={"student_id": "stu-1", "course_id": course_id, "academic_year": YEAR},
    )
    assert r.status_code == 201, r.json()
    sheet_id = r.json()["id"]
    url = f"/api/v1/grades/sheets/{sheet_id}/evaluations"
    assert client.post(url, headers=TEACHER, json={"eval_type": "CC", "raw_score": "14", "expected_version": 1}).status_code == 200
    assert client.post(url, headers=TEACHER, json={"eval_type": "EXAM", "raw_score": "12", "expected_version": 2}).status_code == 200
    assert client.post(f"/api/v1/grades/sheets/{sheet_id}/submit", headers=TEACHER).status_code == 200
    r = client.post("/api/v1/grades/publish", headers=ADMIN, json={"course_id": course_id, "academic_year": YEAR})
    assert r.status_code == 200, r.json()
    return sheet_id


def test_missing_identity_headers_returns_401() -> None:
    client = _client()
    try:
        r = client.post(
            "/api/v1/grades/sheets",
            json={"student_id": "stu-1", "course_id": str(uuid4()), "academic_year": YEAR},
        )
        assert r.status_code == 401
    finally:
        app.dependency_overrides.clear()


def test_unknown_role_returns_403() -> None:
    client = _client()
    try:
        r = client.put(
            f"/api/v1/grades/schemes/{uuid4()}",
            headers={"X-Actor-Id": "x", "X-Actor-Role": "HACKER"},
            json={"ue_type": "THEORY", "cc_weight": "40", "tp_weight": "0", "exam_weight": "60"},
        )
        assert r.status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_only_admin_can_create_sheet() -> None:
    client = _client()
    try:
        body = {"student_id": "stu-1", "course_id": str(uuid4()), "academic_year": YEAR}
        assert client.post("/api/v1/grades/sheets", headers=TEACHER, json=body).status_code == 403
        assert client.post("/api/v1/grades/sheets", headers=STUDENT_1, json=body).status_code == 403
        assert client.post("/api/v1/grades/sheets", headers=ADMIN, json=body).status_code == 201
    finally:
        app.dependency_overrides.clear()


def test_claim_requires_student_owner_of_the_sheet() -> None:
    client = _client()
    try:
        sheet_id = _published_sheet(client)
        body = {"sheet_id": sheet_id, "reason": "Erreur de report de la note."}
        assert client.post("/api/v1/grades/claims", headers=TEACHER, json=body).status_code == 403
        assert client.post("/api/v1/grades/claims", headers=ADMIN, json=body).status_code == 403
        assert client.post("/api/v1/grades/claims", headers=STUDENT_2, json=body).status_code == 403
        assert client.post("/api/v1/grades/claims", headers=STUDENT_1, json=body).status_code == 201
    finally:
        app.dependency_overrides.clear()


def test_claim_student_id_comes_from_actor_not_from_body() -> None:
    client = _client()
    try:
        sheet_id = _published_sheet(client)
        r = client.post(
            "/api/v1/grades/claims",
            headers=STUDENT_1,
            json={"sheet_id": sheet_id, "student_id": "stu-999", "reason": "Erreur de report de la note."},
        )
        assert r.status_code == 201, r.json()
        assert r.json()["student_id"] == "stu-1"
    finally:
        app.dependency_overrides.clear()


def test_transcript_access_rules() -> None:
    client = _client()
    try:
        _published_sheet(client)
        url = "/api/v1/grades/transcripts/stu-1"
        params = {"academic_year": YEAR}
        assert client.get(url, params=params).status_code == 401
        assert client.get(url, params=params, headers=STUDENT_2).status_code == 403
        assert client.get(url, params=params, headers=TEACHER).status_code == 403
        assert client.get(url, params=params, headers=STUDENT_1).status_code == 200
        assert client.get(url, params=params, headers=ADMIN).status_code == 200
    finally:
        app.dependency_overrides.clear()