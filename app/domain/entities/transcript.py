# app/domain/entities/transcript.py
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4


@dataclass(frozen=True)
class Transcript:
    """Relevé de notes figé pour un étudiant et une année académique."""

    student_id: str
    academic_year: str
    content: dict[str, Any]
    total_credits: int
    generated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    id: UUID = field(default_factory=uuid4)