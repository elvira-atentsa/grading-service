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

ZERO = Decimal("0")


def component_value(
    evaluations: dict[str, Evaluation],
    eval_type: EvaluationType,
    label: str,
) -> tuple[Decimal, bool]:
    """Retourne (valeur, absent). ABS compte 0 ; une composante jamais saisie bloque le calcul."""
    ev = evaluations.get(eval_type.value)
    if ev is None:
        raise DomainCalculationError(f"Note de {label} manquante.")
    if ev.score.is_absent or ev.score.value is None:
        return ZERO, True
    return ev.score.value, False


def effective_exam(evaluations: dict[str, Evaluation]) -> tuple[Decimal, bool]:
    """Note d'examen retenue : le rattrapage la remplace s'il est supérieur (absence comprise)."""
    exam_val, exam_absent = component_value(evaluations, EvaluationType.EXAM, "l'examen")
    resit = evaluations.get(EvaluationType.RESIT.value)
    if resit is not None and not resit.score.is_absent and resit.score.value is not None:
        if resit.score.value > exam_val:
            return resit.score.value, False
    return exam_val, exam_absent


def build_result(
    weighted_sum: Decimal,
    total_weight: Decimal,
    scheme: GradingScheme,
    course_credits: int,
    has_absence: bool,
) -> CalculationResult:
    if total_weight <= ZERO:
        raise DomainCalculationError("La somme des poids applicables est nulle.")
    average = round_grade(weighted_sum / total_weight)
    validated = average >= scheme.pass_mark and not has_absence
    credits = course_credits if validated else 0
    return CalculationResult(
        average=average,
        ue_validated=validated,
        credits_earned=credits,
        has_absence=has_absence,
    )


class TheoryAverageStrategy(IAverageStrategy):
    """Stratégie pour une UE théorique (CC + Examen, avec rattrapage éventuel)."""

    def compute(
        self,
        evaluations: dict[str, Evaluation],
        scheme: GradingScheme,
        course_credits: int,
    ) -> CalculationResult:
        cc_val, cc_absent = component_value(evaluations, EvaluationType.CC, "CC")
        exam_val, exam_absent = effective_exam(evaluations)

        total_weight = scheme.cc_weight.value + scheme.exam_weight.value
        weighted_sum = (cc_val * scheme.cc_weight.value) + (exam_val * scheme.exam_weight.value)
        return build_result(weighted_sum, total_weight, scheme, course_credits, cc_absent or exam_absent)