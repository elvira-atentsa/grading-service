from __future__ import annotations

from app.domain.entities.grading_scheme import UEType
from app.domain.strategies.base import IAverageStrategy
from app.domain.strategies.internship import InternshipAverageStrategy
from app.domain.strategies.practical import PracticalAverageStrategy
from app.domain.strategies.theory import TheoryAverageStrategy


class AverageStrategyFactory:
    """Sélectionne la stratégie de calcul adaptée au type d'UE (Factory)."""

    _STRATEGIES: dict[UEType, type[IAverageStrategy]] = {
        UEType.THEORY: TheoryAverageStrategy,
        UEType.PRACTICAL: PracticalAverageStrategy,
        UEType.INTERNSHIP: InternshipAverageStrategy,
    }

    @classmethod
    def for_ue_type(cls, ue_type: UEType) -> IAverageStrategy:
        strategy_cls = cls._STRATEGIES.get(ue_type)
        if strategy_cls is None:
            raise ValueError(f"Aucune stratégie définie pour le type d'UE : {ue_type}")
        return strategy_cls()