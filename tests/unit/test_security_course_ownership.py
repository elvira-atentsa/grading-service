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


def _setup(client: TestClient, with_ref: bool = True) -> tuple[str, str]:
    course_id = str(uuid4())
    if with_ref:
        r_ref = client.put(
            f"/api/v1/grades/course-refs/{course_id}",
            headers=ADMIN,
            json={"code": "INF4057", "title": "Archi", "credits": 6, "teacher_id": "prof-1"},
        )
        assert r_ref.status_code == 200, r_ref.json()
    r = client.post(
        "/api/v1/grades/sheets",
        headers=ADMIN,
        json={"student_id": "stu-1", "course_id": course_id, "academic_year": YEAR},
    )
    assert r.status_code == 201, r.json()
    return course_id, r.json()["id"]


def test_non_owner_teacher_cannot_enter_grade() -> None:
    client = _client()
    try:
        _, sheet_id = _setup(client)
        body = {"eval_type": "CC", "raw_score": "12", "expected_version": 1}
        url = f"/api/v1/grades/sheets/{sheet_id}/evaluations"
        assert client.post(url, headers=OTHER, json=body).status_code == 403
        assert client.post(url, headers=OWNER, json=body).status_code == 200
    finally:
        app.dependency_overrides.clear()


def test_non_owner_teacher_cannot_submit() -> None:
    client = _client()
    try:
        _, sheet_id = _setup(client)
        r = client.post(f"/api/v1/grades/sheets/{sheet_id}/submit", headers=OTHER)
        assert r.status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_unknown_course_ref_is_rejected() -> None:
    client = _client()
    try:
        _, sheet_id = _setup(client, with_ref=False)
        body = {"eval_type": "CC", "raw_score": "12", "expected_version": 1}
        r = client.post(f"/api/v1/grades/sheets/{sheet_id}/evaluations", headers=OWNER, json=body)
        assert r.status_code == 409
    finally:
        app.dependency_overrides.clear()


def test_credits_come_from_course_ref_not_from_client() -> None:
    client = _client()
    try:
        course_id, sheet_id = _setup(client)
        r_scheme = client.put(
            f"/api/v1/grades/schemes/{course_id}",
            headers=ADMIN,
            json={"ue_type": "THEORY", "cc_weight": "40", "tp_weight": "0", "exam_weight": "60"},
        )
        assert r_scheme.status_code == 200, r_scheme.json()
        url = f"/api/v1/grades/sheets/{sheet_id}/evaluations"
        # Le client essaie d'imposer 99 crédits : la valeur doit être ignorée.
        r1 = client.post(url, headers=OWNER, json={
            "eval_type": "CC", "raw_score": "14", "expected_version": 1, "course_credits": 99})
        assert r1.status_code == 200, r1.json()
        r2 = client.post(url, headers=OWNER, json={
            "eval_type": "EXAM", "raw_score": "16", "expected_version": 2, "course_credits": 99})
        assert r2.status_code == 200, r2.json()
        r3 = client.post(f"/api/v1/grades/sheets/{sheet_id}/submit", headers=OWNER)
        assert r3.status_code == 200, r3.json()
        r = client.post(
            "/api/v1/grades/publish",
            headers=ADMIN,
            json={"course_id": course_id, "academic_year": YEAR, "course_credits": 99},
        )
        assert r.status_code == 200, r.json()
        assert r.json()[0]["credits_earned"] == 6
    finally:
        app.dependency_overrides.clear()