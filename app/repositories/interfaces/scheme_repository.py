from __future__ import annotations

from abc import ABC, abstractmethod
from uuid import UUID

from app.domain.entities.grading_scheme import GradingScheme


class ISchemeRepository(ABC):
    """Contrat d'accès aux barèmes d'UE."""

    @abstractmethod
    def get_by_course_id(self, course_id: UUID) -> GradingScheme | None:
        """Retourne le barème associé à une UE ou None."""

    @abstractmethod
    def save(self, scheme: GradingScheme) -> None:
        """Crée ou met à jour le barème d'une UE."""