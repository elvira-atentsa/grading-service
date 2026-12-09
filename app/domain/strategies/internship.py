from __future__ import annotations

from decimal import Decimal

from app.domain.entities.evaluation import Evaluation, EvaluationType
from app.domain.entities.grading_scheme import GradingScheme
from app.domain.strategies.base import CalculationResult, IAverageStrategy
from app.domain.strategies.theory import build_result, component_value


class InternshipAverageStrategy(IAverageStrategy):
    """Stratégie pour une UE de stage (note de soutenance INTERNSHIP)."""

    def compute(
        self,
        evaluations: dict[str, Evaluation],
        scheme: GradingScheme,
        course_credits: int,
    ) -> CalculationResult:
        value, absent = component_value(evaluations, EvaluationType.INTERNSHIP, "stage")
        return build_result(value, Decimal("1"), scheme, course_credits, absent)