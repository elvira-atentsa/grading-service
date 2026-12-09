from __future__ import annotations

from app.domain.entities.evaluation import Evaluation, EvaluationType
from app.domain.entities.grading_scheme import GradingScheme
from app.domain.strategies.base import CalculationResult, IAverageStrategy
from app.domain.strategies.theory import build_result, component_value, effective_exam


class PracticalAverageStrategy(IAverageStrategy):
    """Stratégie pour une UE pratique (CC + TP + Examen, avec rattrapage éventuel)."""

    def compute(
        self,
        evaluations: dict[str, Evaluation],
        scheme: GradingScheme,
        course_credits: int,
    ) -> CalculationResult:
        cc_val, cc_absent = component_value(evaluations, EvaluationType.CC, "CC")
        tp_val, tp_absent = component_value(evaluations, EvaluationType.TP, "TP")
        exam_val, exam_absent = effective_exam(evaluations)

        total_weight = scheme.cc_weight.value + scheme.tp_weight.value + scheme.exam_weight.value
        weighted_sum = (
            (cc_val * scheme.cc_weight.value)
            + (tp_val * scheme.tp_weight.value)
            + (exam_val * scheme.exam_weight.value)
        )
        return build_result(
            weighted_sum, total_weight, scheme, course_credits, cc_absent or tp_absent or exam_absent
        )