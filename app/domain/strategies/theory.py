from __future__ import annotations

from decimal import Decimal

from app.domain.entities.evaluation import Evaluation, EvaluationType
from app.domain.entities.grading_scheme import GradingScheme
from app.domain.strategies.base import (
    CalculationResult,
    DomainCalculationError,
    IAverageStrategy,
    round_grade,
)


def _effective_exam_score(evaluations: dict[str, Evaluation]) -> Decimal:
    exam = evaluations.get(EvaluationType.EXAM.value)
    resit = evaluations.get(EvaluationType.RESIT.value)

    if exam is None or exam.score.is_absent or exam.score.value is None:
        raise DomainCalculationError("Note d'examen manquante ou marquée ABS.")

    exam_val = exam.score.value
    if resit is not None and not resit.score.is_absent and resit.score.value is not None:
        if resit.score.value > exam_val:
            return resit.score.value
    return exam_val


class TheoryAverageStrategy(IAverageStrategy):
    """Stratégie pour une UE théorique (CC + Examen, avec rattrapage éventuel)."""

    def compute(
        self,
        evaluations: dict[str, Evaluation],
        scheme: GradingScheme,
        course_credits: int,
    ) -> CalculationResult:
        cc = evaluations.get(EvaluationType.CC.value)
        if cc is None or cc.score.is_absent or cc.score.value is None:
            raise DomainCalculationError("Note de CC manquante ou marquée ABS.")

        exam_val = _effective_exam_score(evaluations)
        total_weight = scheme.cc_weight.value + scheme.exam_weight.value
        if total_weight <= Decimal("0"):
            raise DomainCalculationError("Poids CC + Examen nul pour une UE théorique.")

        weighted_sum = (cc.score.value * scheme.cc_weight.value) + (exam_val * scheme.exam_weight.value)
        average = round_grade(weighted_sum / total_weight)
        validated = average >= scheme.pass_mark
        credits = course_credits if validated else 0
        return CalculationResult(average=average, ue_validated=validated, credits_earned=credits)