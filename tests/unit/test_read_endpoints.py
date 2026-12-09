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
STU2 = {"X-Actor-Id": "stu-2", "X-Actor-Role": "STUDENT"}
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


def _course(client: TestClient, with_scheme: bool = True) -> str:
    course_id = str(uuid4())
    if with_scheme:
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


def _new_sheet(client: TestClient, course_id: str, student_id: str) -> str:
    r = client.post(
        f"{BASE}/sheets",
        headers=ADMIN,
        json={"student_id": student_id, "course_id": course_id, "academic_year": YEAR},
    )
    assert r.status_code == 201, r.json()
    return r.json()["id"]


def _grade_and_submit(client: TestClient, sheet_id: str) -> None:
    url = f"{BASE}/sheets/{sheet_id}/evaluations"
    assert client.post(url, headers=OWNER, json={"eval_type": "CC", "raw_score": "14", "expected_version": 1}).status_code == 200
    assert client.post(url, headers=OWNER, json={"eval_type": "EXAM", "raw_score": "12", "expected_version": 2}).status_code == 200
    assert client.post(f"{BASE}/sheets/{sheet_id}/submit", headers=OWNER).status_code == 200


def _published_course(client: TestClient) -> tuple[str, dict[str, str]]:
    course_id = _course(client)
    sheets = {}
    for student in ("stu-1", "stu-2"):
        sheet_id = _new_sheet(client, course_id, student)
        _grade_and_submit(client, sheet_id)
        sheets[student] = sheet_id
    r = client.post(f"{BASE}/publish", headers=ADMIN, json={"course_id": course_id, "academic_year": YEAR})
    assert r.status_code == 200, r.json()
    return course_id, sheets


def test_student_lists_only_own_published_sheets() -> None:
    client = _client()
    try:
        _, sheets = _published_course(client)
        # Une seconde UE où stu-1 a une fiche encore ouverte : elle ne doit pas apparaître
        course_b = _course(client)
        _new_sheet(client, course_b, "stu-1")

        r = client.get(f"{BASE}/sheets", headers=STU1)
        assert r.status_code == 200, r.json()
        assert [s["id"] for s in r.json()] == [sheets["stu-1"]]
    finally:
        app.dependency_overrides.clear()


def test_student_sheet_detail_rules() -> None:
    client = _client()
    try:
        _, sheets = _published_course(client)
        open_sheet = _new_sheet(client, _course(client), "stu-1")

        own = client.get(f"{BASE}/sheets/{sheets['stu-1']}", headers=STU1)
        assert own.status_code == 200, own.json()
        assert len(own.json()["evaluations"]) == 2

        assert client.get(f"{BASE}/sheets/{sheets['stu-2']}", headers=STU1).status_code == 403
        assert client.get(f"{BASE}/sheets/{open_sheet}", headers=STU1).status_code == 403
        assert client.get(f"{BASE}/sheets/{uuid4()}", headers=ADMIN).status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_teacher_can_list_only_owned_course_sheets() -> None:
    client = _client()
    try:
        course_id, sheets = _published_course(client)
        params = {"course_id": course_id, "academic_year": YEAR}

        assert client.get(f"{BASE}/sheets", headers=OWNER).status_code == 422
        assert client.get(f"{BASE}/sheets", headers=OTHER, params=params).status_code == 403

        r = client.get(f"{BASE}/sheets", headers=OWNER, params=params)
        assert r.status_code == 200, r.json()
        assert len(r.json()) == 2

        assert client.get(f"{BASE}/sheets/{sheets['stu-1']}", headers=OTHER).status_code == 403
        assert client.get(f"{BASE}/sheets/{sheets['stu-1']}", headers=OWNER).status_code == 200
    finally:
        app.dependency_overrides.clear()


def test_get_scheme() -> None:
    client = _client()
    try:
        course_id = _course(client, with_scheme=False)
        assert client.get(f"{BASE}/schemes/{course_id}", headers=STU1).status_code == 404

        client.put(
            f"{BASE}/schemes/{course_id}",
            headers=ADMIN,
            json={"ue_type": "THEORY", "cc_weight": "30", "tp_weight": "0", "exam_weight": "70"},
        )
        r = client.get(f"{BASE}/schemes/{course_id}", headers=STU1)
        assert r.status_code == 200, r.json()
        assert r.json()["exam_weight"] == "70.00" or r.json()["exam_weight"] == "70"
    finally:
        app.dependency_overrides.clear()


def test_audit_is_admin_only_and_lists_actions() -> None:
    client = _client()
    try:
        _, sheets = _published_course(client)
        url = f"{BASE}/sheets/{sheets['stu-1']}/audit"

        assert client.get(url, headers=OWNER).status_code == 403
        assert client.get(url, headers=STU1).status_code == 403
        assert client.get(f"{BASE}/sheets/{uuid4()}/audit", headers=ADMIN).status_code == 404

        r = client.get(url, headers=ADMIN)
        assert r.status_code == 200, r.json()
        actions = [e["action"] for e in r.json()]
        assert "EVALUATION_UPSERTED" in actions
        assert "SHEET_PUBLISHED" in actions
    finally:
        app.dependency_overrides.clear()


def test_claims_list_visibility() -> None:
    client = _client()
    try:
        _, sheets = _published_course(client)
        r = client.post(
            f"{BASE}/claims",
            headers=STU1,
            json={"sheet_id": sheets["stu-1"], "reason": "Erreur de report de la note."},
        )
        assert r.status_code == 201, r.json()

        assert len(client.get(f"{BASE}/claims", headers=STU1).json()) == 1
        assert client.get(f"{BASE}/claims", headers=STU2).json() == []
        assert len(client.get(f"{BASE}/claims", headers=OWNER).json()) == 1
        assert client.get(f"{BASE}/claims", headers=OTHER).json() == []
        assert len(client.get(f"{BASE}/claims", headers=ADMIN).json()) == 1
        assert client.get(f"{BASE}/claims", headers=ADMIN, params={"status": "ACCEPTED"}).json() == []
    finally:
        app.dependency_overrides.clear()