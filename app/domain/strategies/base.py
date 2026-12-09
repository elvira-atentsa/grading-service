from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.domain.entities.evaluation import Evaluation
    from app.domain.entities.grading_scheme import GradingScheme


TWO_PLACES = Decimal("0.01")


class DomainCalculationError(Exception):
    """Erreur levée lorsque les évaluations ou le barème ne permettent pas le calcul."""


def round_grade(value: Decimal) -> Decimal:
    """Arrondit une note ou moyenne à 2 décimales en Decimal exact."""
    return value.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class CalculationResult:
    """Résultat du calcul d'une fiche de notes."""

    average: Decimal
    ue_validated: bool
    credits_earned: int
    has_absence: bool = False


class IAverageStrategy(ABC):
    """Contrat commun des stratégies de calcul de moyenne."""

    @abstractmethod
    def compute(
        self,
        evaluations: dict[str, Evaluation],
        scheme: GradingScheme,
        course_credits: int,
    ) -> CalculationResult:
        """Calcule la moyenne, la validation de l'UE et les crédits acquis."""