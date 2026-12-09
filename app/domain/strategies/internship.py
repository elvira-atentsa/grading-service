from __future__ import annotations

from app.domain.entities.evaluation import Evaluation, EvaluationType
from app.domain.entities.grading_scheme import GradingScheme
from app.domain.strategies.base import CalculationResult, IAverageStrategy, round_grade
from app.domain.strategies.theory import DomainCalculationError


class InternshipAverageStrategy(IAverageStrategy):
    """Stratégie pour une UE de stage (note de soutenance INTERNSHIP)."""

    def compute(
        self,
        evaluations: dict[str, Evaluation],
        scheme: GradingScheme,
        course_credits: int,
    ) -> CalculationResult:
        internship_eval = evaluations.get(EvaluationType.INTERNSHIP.value)
        if (
            internship_eval is None
            or internship_eval.score.is_absent
            or internship_eval.score.value is None
        ):
            raise DomainCalculationError("Note de stage manquante ou marquée ABS.")

        average = round_grade(internship_eval.score.value)
        validated = average >= scheme.pass_mark
        credits = course_credits if validated else 0
        return CalculationResult(average=average, ue_validated=validated, credits_earned=credits)