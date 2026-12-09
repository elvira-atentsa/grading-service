# app/domain/entities/claim.py
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from uuid import UUID, uuid4


class ClaimStatus(str, Enum):
    SUBMITTED = "SUBMITTED"
    IN_REVIEW = "IN_REVIEW"
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"


class ClaimStateError(Exception):
    """Levée lorsqu'une transition ou décision sur une réclamation est invalide."""


@dataclass
class Claim:
    """Réclamation déposée par un étudiant sur une fiche publiée."""

    sheet_id: UUID
    student_id: str
    reason: str
    status: ClaimStatus = ClaimStatus.SUBMITTED
    teacher_opinion: str | None = None
    decision_reason: str | None = None
    decided_by: str | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    decided_at: datetime | None = None
    id: UUID = field(default_factory=uuid4)

    def add_opinion(self, opinion: str) -> None:
        if self.status in {ClaimStatus.ACCEPTED, ClaimStatus.REJECTED}:
            raise ClaimStateError("Impossible d'ajouter un avis sur une réclamation déjà clôturée.")
        if not opinion or not opinion.strip():
            raise ClaimStateError("L'avis de l'enseignant ne peut pas être vide.")
        self.teacher_opinion = opinion.strip()
        self.status = ClaimStatus.IN_REVIEW

    def accept(self, decided_by: str, decision_reason: str, now: datetime | None = None) -> None:
        if self.status in {ClaimStatus.ACCEPTED, ClaimStatus.REJECTED}:
            raise ClaimStateError("La réclamation est déjà clôturée.")
        if not decision_reason or not decision_reason.strip():
            raise ClaimStateError("Une justification est obligatoire pour accepter une réclamation.")
        self.status = ClaimStatus.ACCEPTED
        self.decided_by = decided_by
        self.decision_reason = decision_reason.strip()
        self.decided_at = now or datetime.now(timezone.utc)

    def reject(self, decided_by: str, decision_reason: str, now: datetime | None = None) -> None:
        if self.status in {ClaimStatus.ACCEPTED, ClaimStatus.REJECTED}:
            raise ClaimStateError("La réclamation est déjà clôturée.")
        if not decision_reason or not decision_reason.strip():
            raise ClaimStateError("Une justification est obligatoire pour rejeter une réclamation.")
        self.status = ClaimStatus.REJECTED
        self.decided_by = decided_by
        self.decision_reason = decision_reason.strip()
        self.decided_at = now or datetime.now(timezone.utc)