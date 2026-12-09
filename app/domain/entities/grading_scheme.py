from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from uuid import UUID, uuid4

from app.domain.value_objects import HUNDRED, Weight


class UEType(str, Enum):
    THEORY = "THEORY"
    PRACTICAL = "PRACTICAL"
    INTERNSHIP = "INTERNSHIP"


class InvalidSchemeError(Exception):
    """Levée lorsque les poids ou paramètres d'un barème sont invalides."""


@dataclass
class GradingScheme:
    """Barème d'évaluation d'une UE."""

    course_id: UUID
    ue_type: UEType
    cc_weight: Weight
    tp_weight: Weight
    exam_weight: Weight
    pass_mark: Decimal = Decimal("10.00")
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        total = self.cc_weight.value + self.tp_weight.value + self.exam_weight.value
        if total != HUNDRED:
            raise InvalidSchemeError(
                f"La somme des poids ({total}) doit être égale à {HUNDRED}."
            )
        if self.pass_mark < Decimal("0") or self.pass_mark > Decimal("20"):
            raise InvalidSchemeError("Le seuil de validation doit être compris entre 0 et 20.")