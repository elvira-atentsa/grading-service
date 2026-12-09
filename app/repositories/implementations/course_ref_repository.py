from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.grading_models import CourseRefModel
from app.repositories.interfaces.course_ref_repository import CourseRef, ICourseRefRepository


class SqlAlchemyCourseRefRepository(ICourseRefRepository):
    def __init__(self, session: Session) -> None:
        self._session = session

    def get(self, course_id: UUID) -> CourseRef | None:
        m = self._session.get(CourseRefModel, course_id)
        if m is None:
            return None
        return CourseRef(
            course_id=m.course_id, code=m.code, title=m.title,
            credits=m.credits, teacher_id=m.teacher_id, status=m.status,
        )

    def upsert(self, ref: CourseRef) -> None:
        m = self._session.get(CourseRefModel, ref.course_id)
        if m is None:
            m = CourseRefModel(course_id=ref.course_id)
            self._session.add(m)
        m.code, m.title, m.credits = ref.code, ref.title, ref.credits
        m.teacher_id, m.status = ref.teacher_id, ref.status
        m.synced_at = datetime.now(timezone.utc)