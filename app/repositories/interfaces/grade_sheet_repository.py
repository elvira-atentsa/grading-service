from __future__ import annotations

from abc import ABC, abstractmethod
from uuid import UUID

from app.domain.entities.grade_sheet import GradeSheet
from app.domain.states import GradeSheetStatus


class IGradeSheetReader(ABC):
    """Lecture ciblée des fiches de notes (ISP)."""

    @abstractmethod
    def get_by_id(self, sheet_id: UUID) -> GradeSheet | None:
        """Retourne une fiche par son identifiant ou None."""

    @abstractmethod
    def get_by_student_course_year(
        self,
        student_id: str,
        course_id: UUID,
        academic_year: str,
    ) -> GradeSheet | None:
        """Retourne la fiche unique pour (étudiant, UE, année académique)."""

    @abstractmethod
    def list_filtered(
        self,
        course_id: UUID | None = None,
        academic_year: str | None = None,
        status: GradeSheetStatus | None = None,
        student_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[GradeSheet]:
        """Liste paginée des fiches selon les filtres fournis."""


class IGradeSheetWriter(ABC):
    """Écriture et mise à jour des fiches de notes (ISP)."""

    @abstractmethod
    def add(self, sheet: GradeSheet) -> None:
        """Ajoute une nouvelle fiche dans la session courante."""

    @abstractmethod
    def save(self, sheet: GradeSheet, expected_version: int | None = None) -> None:
        """Met à jour une fiche existante avec contrôle de concurrence optimiste."""


class IGradeSheetRepository(IGradeSheetReader, IGradeSheetWriter, ABC):
    """Contrat complet d'accès aux fiches de notes."""