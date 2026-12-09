from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from app.domain.entities.evaluation import Evaluation, EvaluationType
from app.domain.entities.grading_scheme import GradingScheme
from app.domain.states import GradeSheetStatus, SheetAction, resolve_transition
from app.domain.strategies.base import IAverageStrategy
from app.domain.value_objects import Score


class SheetNotEditableError(Exception):
    """Levée lorsqu'on tente de modifier une fiche qui n'est pas OPEN."""


@dataclass
class GradeSheet:
    """Racine d'agrégat représentant la fiche de notes d'un étudiant pour une UE."""

    student_id: str
    course_id: UUID
    academic_year: str
    status: GradeSheetStatus = GradeSheetStatus.OPEN
    average: Decimal | None = None
    ue_validated: bool | None = None
    credits_earned: int = 0
    version: int = 1
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    published_at: datetime | None = None
    id: UUID = field(default_factory=uuid4)
    evaluations: dict[str, Evaluation] = field(default_factory=dict)

    def set_evaluation(
        self,
        eval_type: EvaluationType,
        score: Score,
        author: str,
        now: datetime | None = None,
    ) -> Evaluation:
        if self.status != GradeSheetStatus.OPEN:
            raise SheetNotEditableError(
                f"Impossible de modifier une évaluation lorsque la fiche est {self.status.value}."
            )
        timestamp = now or datetime.now(timezone.utc)
        existing = self.evaluations.get(eval_type.value)
        if existing is not None:
            existing.score = score
            existing.entered_by = author
            existing.entered_at = timestamp
            evaluation = existing
        else:
            evaluation = Evaluation(
                sheet_id=self.id,
                eval_type=eval_type,
                score=score,
                entered_by=author,
                entered_at=timestamp,
            )
            self.evaluations[eval_type.value] = evaluation

        self.version += 1
        self.updated_at = timestamp
        return evaluation

    def compute(
        self,
        strategy: IAverageStrategy,
        scheme: GradingScheme,
        course_credits: int,
        now: datetime | None = None,
    ) -> None:
        result = strategy.compute(self.evaluations, scheme, course_credits)
        self.average = result.average
        self.ue_validated = result.ue_validated
        self.credits_earned = result.credits_earned
        self.updated_at = now or datetime.now(timezone.utc)

    def submit(self, actor_role: str = "TEACHER", now: datetime | None = None) -> None:
        timestamp = now or datetime.now(timezone.utc)
        self.status = resolve_transition(self.status, SheetAction.SUBMIT, actor_role)
        self.version += 1
        self.updated_at = timestamp

    def publish(self, actor_role: str = "ADMIN", now: datetime | None = None) -> None:
        timestamp = now or datetime.now(timezone.utc)
        self.status = resolve_transition(self.status, SheetAction.PUBLISH, actor_role)
        self.published_at = timestamp
        self.version += 1
        self.updated_at = timestamp

    def return_for_correction(self, actor_role: str = "ADMIN", now: datetime | None = None) -> None:
        timestamp = now or datetime.now(timezone.utc)
        self.status = resolve_transition(self.status, SheetAction.RETURN_FOR_CORRECTION, actor_role)
        self.version += 1
        self.updated_at = timestamp

    def reopen(self, reason: str, actor_role: str = "ADMIN", now: datetime | None = None) -> None:
        timestamp = now or datetime.now(timezone.utc)
        self.status = resolve_transition(self.status, SheetAction.REOPEN, actor_role, reason=reason)
        self.version += 1
        self.updated_at = timestamp

    def lock(self, actor_role: str = "ADMIN", now: datetime | None = None) -> None:
        timestamp = now or datetime.now(timezone.utc)
        self.status = resolve_transition(self.status, SheetAction.LOCK, actor_role)
        self.version += 1
        self.updated_at = timestamp