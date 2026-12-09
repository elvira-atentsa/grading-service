from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

MIN_SCORE = Decimal("0")
MAX_SCORE = Decimal("20")
MIN_WEIGHT = Decimal("0")
HUNDRED = Decimal("100")


def _to_decimal(raw: Decimal | int | str, field_name: str) -> Decimal:
    """Convertit une valeur numérique en Decimal exact (sans passer par float)."""
    if isinstance(raw, bool) or isinstance(raw, float):
        raise ValueError(f"{field_name} doit être fourni sous forme de Decimal, int ou str (pas float/bool).")
    try:
        dec = raw if isinstance(raw, Decimal) else Decimal(str(raw).strip())
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{field_name} invalide : {raw!r}") from exc

    if dec.is_nan() or dec.is_infinite():
        raise ValueError(f"{field_name} ne peut pas être NaN ou infini.")
    return dec


@dataclass(frozen=True)
class Score:
    """Objet-valeur représentant une note sur 20 ou une absence (ABS)."""

    value: Decimal | None
    is_absent: bool = False

    def __post_init__(self) -> None:
        if self.is_absent:
            if self.value is not None:
                raise ValueError("Une note marquée ABS ne doit pas porter de valeur numérique.")
            return

        if self.value is None:
            raise ValueError("Une note non absente doit avoir une valeur numérique.")

        dec = _to_decimal(self.value, "score")
        if dec < MIN_SCORE or dec > MAX_SCORE:
            raise ValueError(f"La note ({dec}) doit être comprise entre {MIN_SCORE} et {MAX_SCORE}.")

        object.__setattr__(self, "value", dec)

    @classmethod
    def absent(cls) -> Score:
        return cls(value=None, is_absent=True)

    @classmethod
    def from_raw(cls, raw: Decimal | int | str, is_absent: bool = False) -> Score:
        if is_absent:
            if raw is not None:
                raise ValueError("Une note marquée ABS ne doit pas porter de valeur numérique.")
            return cls.absent()
        if raw is None:
            raise ValueError("Une note non absente ne peut pas être None.")
        return cls(value=_to_decimal(raw, "score"), is_absent=False)


@dataclass(frozen=True)
class Weight:
    """Objet-valeur représentant un poids de composante dans un barème (>= 0)."""

    value: Decimal

    def __post_init__(self) -> None:
        dec = _to_decimal(self.value, "poids")
        if dec < MIN_WEIGHT:
            raise ValueError(f"Le poids ({dec}) doit être supérieur ou égal à {MIN_WEIGHT}.")
        object.__setattr__(self, "value", dec)

    @classmethod
    def from_raw(cls, raw: Decimal | int | str) -> Weight:
        return cls(value=_to_decimal(raw, "poids"))