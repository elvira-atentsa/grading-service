from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True)
class CourseRef:
    course_id: UUID
    code: str
    title: str
    credits: int
    teacher_id: str
    status: str = "ACTIVE"


class ICourseRefRepository(ABC):
    @abstractmethod
    def get(self, course_id: UUID) -> CourseRef | None: ...

    @abstractmethod
    def upsert(self, ref: CourseRef) -> None: ...