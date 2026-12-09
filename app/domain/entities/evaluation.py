from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from uuid import UUID, uuid4

from app.domain.value_objects import Score


class EvaluationType(str, Enum):
    CC = "CC"
    TP = "TP"
    EXAM = "EXAM"
    RESIT = "RESIT"
    INTERNSHIP = "INTERNSHIP"


@dataclass
class Evaluation:
    """Évaluation d'un type donné rattachée à une fiche de notes."""

    sheet_id: UUID
    eval_type: EvaluationType
    score: Score
    entered_by: str
    entered_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    id: UUID = field(default_factory=uuid4)