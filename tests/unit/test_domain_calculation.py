from decimal import Decimal
from uuid import uuid4

import pytest

from app.domain.entities.evaluation import EvaluationType
from app.domain.entities.grade_sheet import GradeSheet, SheetNotEditableError
from app.domain.entities.grading_scheme import GradingScheme, UEType
from app.domain.strategies.factory import AverageStrategyFactory
from app.domain.value_objects import Score, Weight


def test_theory_average_with_resit_replacing_lower_exam() -> None:
    course_id = uuid4()
    scheme = GradingScheme(
        course_id=course_id,
        ue_type=UEType.THEORY,
        cc_weight=Weight.from_raw("40"),
        tp_weight=Weight.from_raw("0"),
        exam_weight=Weight.from_raw("60"),
        pass_mark=Decimal("10.00"),
    )

    sheet = GradeSheet(student_id="stu-2026-001", course_id=course_id, academic_year="2026-2027")
    sheet.set_evaluation(EvaluationType.CC, Score.from_raw("12.00"), author="prof-1")
    sheet.set_evaluation(EvaluationType.EXAM, Score.from_raw("06.00"), author="prof-1")
    # Rattrapage supérieur à l'examen (14 > 6) : doit remplacer l'examen
    sheet.set_evaluation(EvaluationType.RESIT, Score.from_raw("14.00"), author="prof-1")

    strategy = AverageStrategyFactory.for_ue_type(scheme.ue_type)
    sheet.compute(strategy=strategy, scheme=scheme, course_credits=6)

    # (12 * 40 + 14 * 60) / 100 = (480 + 840) / 100 = 13.20
    assert sheet.average == Decimal("13.20")
    assert sheet.ue_validated is True
    assert sheet.credits_earned == 6


def test_cannot_modify_evaluation_after_publish() -> None:
    course_id = uuid4()
    scheme = GradingScheme(
        course_id=course_id,
        ue_type=UEType.THEORY,
        cc_weight=Weight.from_raw("40"),
        tp_weight=Weight.from_raw("0"),
        exam_weight=Weight.from_raw("60"),
    )

    sheet = GradeSheet(student_id="stu-2026-002", course_id=course_id, academic_year="2026-2027")
    sheet.set_evaluation(EvaluationType.CC, Score.from_raw("11.00"), author="prof-1")
    sheet.set_evaluation(EvaluationType.EXAM, Score.from_raw("13.00"), author="prof-1")

    strategy = AverageStrategyFactory.for_ue_type(scheme.ue_type)
    sheet.compute(strategy=strategy, scheme=scheme, course_credits=4)
    sheet.submit(actor_role="TEACHER")
    sheet.publish(actor_role="ADMIN")

    with pytest.raises(SheetNotEditableError):
        sheet.set_evaluation(EvaluationType.CC, Score.from_raw("18.00"), author="prof-1")