from __future__ import annotations

from decimal import Decimal

from app.domain.entities.evaluation import Evaluation, EvaluationType
from app.domain.entities.grading_scheme import GradingScheme
from app.domain.strategies.base import CalculationResult, IAverageStrategy, round_grade
from app.domain.strategies.theory import DomainCalculationError, _effective_exam_score


class PracticalAverageStrategy(IAverageStrategy):
    """Stratégie pour une UE pratique (CC + TP + Examen, avec rattrapage éventuel)."""

    def compute(
        self,
        evaluations: dict[str, Evaluation],
        scheme: GradingScheme,
        course_credits: int,
    ) -> CalculationResult:
        cc = evaluations.get(EvaluationType.CC.value)
        tp = evaluations.get(EvaluationType.TP.value)
        if cc is None or cc.score.is_absent or cc.score.value is None:
            raise DomainCalculationError("Note de CC manquante ou marquée ABS.")
        if tp is None or tp.score.is_absent or tp.score.value is None:
            raise DomainCalculationError("Note de TP manquante ou marquée ABS.")

        exam_val = _effective_exam_score(evaluations)
        total_weight = scheme.cc_weight.value + scheme.tp_weight.value + scheme.exam_weight.value
        if total_weight <= Decimal("0"):
            raise DomainCalculationError("Somme des poids nulle pour une UE pratique.")

        weighted_sum = (
            (cc.score.value * scheme.cc_weight.value)
            + (tp.score.value * scheme.tp_weight.value)
            + (exam_val * scheme.exam_weight.value)
        )
        average = round_grade(weighted_sum / total_weight)
        validated = average >= scheme.pass_mark
        credits = course_credits if validated else 0
        return CalculationResult(average=average, ue_validated=validated, credits_earned=credits)