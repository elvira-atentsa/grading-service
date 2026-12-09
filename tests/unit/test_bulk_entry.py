from decimal import Decimal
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


def _course(client: TestClient, students: list[str]) -> tuple[str, dict[str, str]]:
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
    sheets = {}
    for student in students:
        r = client.post(
            f"{BASE}/sheets",
            headers=ADMIN,
            json={"student_id": student, "course_id": course_id, "academic_year": YEAR},
        )
        assert r.status_code == 201, r.json()
        sheets[student] = r.json()["id"]
    return course_id, sheets


def _bulk(client: TestClient, course_id: str, eval_type: str, entries: list[dict], headers=OWNER):
    return client.post(
        f"{BASE}/courses/{course_id}/evaluations/bulk",
        headers=headers,
        json={"academic_year": YEAR, "eval_type": eval_type, "entries": entries},
    )


def test_bulk_entry_for_a_whole_class() -> None:
    client = _client()
    try:
        course_id, sheets = _course(client, ["stu-1", "stu-2", "stu-3"])

        r = _bulk(client, course_id, "CC", [
            {"student_id": "stu-1", "raw_score": "14"},
            {"student_id": "stu-2", "is_absent": True},
            {"student_id": "stu-3", "raw_score": "9.5"},
        ])
        assert r.status_code == 200, r.json()
        assert len(r.json()) == 3

        r = _bulk(client, course_id, "EXAM", [
            {"student_id": "stu-1", "raw_score": "12"},
            {"student_id": "stu-2", "raw_score": "10"},
            {"student_id": "stu-3", "raw_score": "15"},
        ])
        assert r.status_code == 200, r.json()
        averages = {s["student_id"]: Decimal(s["average"]) for s in r.json()}
        # (14*40 + 12*60)/100 = 12.80 ; (0*40 + 10*60)/100 = 6.00 (CC absent) ; (9.5*40 + 15*60)/100 = 12.80
        assert averages == {"stu-1": Decimal("12.80"), "stu-2": Decimal("6.00"), "stu-3": Decimal("12.80")}

        detail = client.get(f"{BASE}/sheets/{sheets['stu-2']}", headers=OWNER).json()
        cc = next(e for e in detail["evaluations"] if e["type"] == "CC")
        assert cc["is_absent"] is True
        assert cc["score"] is None

        audit = client.get(f"{BASE}/sheets/{sheets['stu-1']}/audit", headers=ADMIN).json()
        assert any(e["action"] == "EVALUATION_UPSERTED" and e["reason"] == "Saisie en lot" for e in audit)
    finally:
        app.dependency_overrides.clear()


def test_bulk_entry_is_all_or_nothing_for_unknown_student() -> None:
    client = _client()
    try:
        course_id, sheets = _course(client, ["stu-1", "stu-2"])

        r = _bulk(client, course_id, "CC", [
            {"student_id": "stu-1", "raw_score": "14"},
            {"student_id": "stu-inconnu", "raw_score": "12"},
        ])
        assert r.status_code == 404, r.json()
        assert "stu-inconnu" in r.json()["detail"]

        # La première ligne valide n'a pas été enregistrée
        detail = client.get(f"{BASE}/sheets/{sheets['stu-1']}", headers=OWNER).json()
        assert detail["evaluations"] == []
        assert detail["version"] == 1
    finally:
        app.dependency_overrides.clear()


def test_bulk_entry_refuses_a_submitted_sheet_and_cancels_everything() -> None:
    client = _client()
    try:
        course_id, sheets = _course(client, ["stu-1", "stu-4"])

        url = f"{BASE}/sheets/{sheets['stu-4']}/evaluations"
        assert client.post(url, headers=OWNER, json={"eval_type": "CC", "raw_score": "10", "expected_version": 1}).status_code == 200
        assert client.post(url, headers=OWNER, json={"eval_type": "EXAM", "raw_score": "11", "expected_version": 2}).status_code == 200
        assert client.post(f"{BASE}/sheets/{sheets['stu-4']}/submit", headers=OWNER).status_code == 200

        r = _bulk(client, course_id, "CC", [
            {"student_id": "stu-1", "raw_score": "14"},
            {"student_id": "stu-4", "raw_score": "15"},
        ])
        assert r.status_code == 409, r.json()
        assert "stu-4" in r.json()["detail"]

        detail = client.get(f"{BASE}/sheets/{sheets['stu-1']}", headers=OWNER).json()
        assert detail["evaluations"] == []
    finally:
        app.dependency_overrides.clear()


def test_bulk_entry_access_and_validation_rules() -> None:
    client = _client()
    try:
        course_id, _ = _course(client, ["stu-1", "stu-2"])
        one = [{"student_id": "stu-1", "raw_score": "14"}]

        assert _bulk(client, course_id, "CC", one, headers=OTHER).status_code == 403
        assert _bulk(client, course_id, "CC", one, headers=STU1).status_code == 403
        assert _bulk(client, str(uuid4()), "CC", one).status_code == 409

        duplicate = [
            {"student_id": "stu-1", "raw_score": "14"},
            {"student_id": "stu-1", "raw_score": "15"},
        ]
        assert _bulk(client, course_id, "CC", duplicate).status_code == 422
        assert _bulk(client, course_id, "CC", []).status_code == 422
        assert _bulk(client, course_id, "CC", [{"student_id": "stu-1", "raw_score": "25"}]).status_code == 422

        # L'administrateur peut aussi saisir en lot
        assert _bulk(client, course_id, "CC", one, headers=ADMIN).status_code == 200
    finally:
        app.dependency_overrides.clear()