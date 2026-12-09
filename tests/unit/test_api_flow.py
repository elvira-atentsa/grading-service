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


def test_api_scheme_entry_submit_publish_and_transcript() -> None:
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

    try:
        course_id = str(uuid4())
        student_id = "stu-api-001"
        academic_year = "2026-2027"

        r_scheme = client.put(
            f"/api/v1/grades/schemes/{course_id}",
            headers=ADMIN,
            json={
                "ue_type": "THEORY",
                "cc_weight": "40",
                "tp_weight": "0",
                "exam_weight": "60",
                "pass_mark": "10.00",
            },
        )
        assert r_scheme.status_code == 200, r_scheme.json()

        r_ref = client.put(
            f"/api/v1/grades/course-refs/{course_id}",
            headers=ADMIN,
            json={
                "code": "INF4057",
                "title": "Architecture",
                "credits": 6,
                "teacher_id": "prof-1",
            },
        )
        assert r_ref.status_code == 200, r_ref.json()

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

        r_cc = client.post(
            f"/api/v1/grades/sheets/{sheet_id}/evaluations",
            headers=TEACHER,
            json={
                "eval_type": "CC",
                "raw_score": "14.00",
                "is_absent": False,
                "expected_version": 1,
            },
        )
        assert r_cc.status_code == 200, r_cc.json()
        assert r_cc.json()["version"] == 2

        r_exam = client.post(
            f"/api/v1/grades/sheets/{sheet_id}/evaluations",
            headers=TEACHER,
            json={
                "eval_type": "EXAM",
                "raw_score": "16.00",
                "is_absent": False,
                "expected_version": 2,
            },
        )
        assert r_exam.status_code == 200, r_exam.json()

        r_submit = client.post(
            f"/api/v1/grades/sheets/{sheet_id}/submit",
            headers=TEACHER,
        )
        assert r_submit.status_code == 200, r_submit.json()
        assert r_submit.json()["status"] == "SUBMITTED"

        r_publish = client.post(
            "/api/v1/grades/publish",
            headers=ADMIN,
            json={
                "course_id": course_id,
                "academic_year": academic_year,
            },
        )
        assert r_publish.status_code == 200, r_publish.json()
        assert r_publish.json()[0]["status"] == "PUBLISHED"
        # (14 * 40 + 16 * 60) / 100 = 15.20
        assert r_publish.json()[0]["average"] == "15.20"
        assert r_publish.json()[0]["credits_earned"] == 6

        r_transcript = client.get(
            f"/api/v1/grades/transcripts/{student_id}",
            params={"academic_year": academic_year},
        )
        assert r_transcript.status_code == 200
        assert r_transcript.json()["total_credits"] == 6
    finally:
        app.dependency_overrides.clear()