from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class GradeSheetStatus(str, Enum):
    """États possibles d'une fiche de notes (section 2.4)."""

    OPEN = "OPEN"
    SUBMITTED = "SUBMITTED"
    PUBLISHED = "PUBLISHED"
    LOCKED = "LOCKED"


class SheetAction(str, Enum):
    """Actions modifiant l'état d'une fiche de notes."""

    SUBMIT = "SUBMIT"
    PUBLISH = "PUBLISH"
    RETURN_FOR_CORRECTION = "RETURN_FOR_CORRECTION"
    REOPEN = "REOPEN"
    LOCK = "LOCK"


class InvalidStateTransitionError(Exception):
    """Levée lorsqu'une transition d'état ou un rôle est interdit."""


@dataclass(frozen=True)
class _TransitionRule:
    target: GradeSheetStatus
    allowed_roles: frozenset[str]
    requires_reason: bool = False


# Table des transitions autorisées (section 2.4 et RG7)
_TRANSITIONS: dict[tuple[GradeSheetStatus, SheetAction], _TransitionRule] = {
    (GradeSheetStatus.OPEN, SheetAction.SUBMIT): _TransitionRule(
        target=GradeSheetStatus.SUBMITTED,
        allowed_roles=frozenset({"TEACHER", "ADMIN"}),
    ),
    (GradeSheetStatus.SUBMITTED, SheetAction.PUBLISH): _TransitionRule(
        target=GradeSheetStatus.PUBLISHED,
        allowed_roles=frozenset({"ADMIN"}),
    ),
    (GradeSheetStatus.SUBMITTED, SheetAction.RETURN_FOR_CORRECTION): _TransitionRule(
        target=GradeSheetStatus.OPEN,
        allowed_roles=frozenset({"ADMIN"}),
    ),
    (GradeSheetStatus.PUBLISHED, SheetAction.REOPEN): _TransitionRule(
        target=GradeSheetStatus.OPEN,
        allowed_roles=frozenset({"ADMIN"}),
        requires_reason=True,
    ),
    (GradeSheetStatus.PUBLISHED, SheetAction.LOCK): _TransitionRule(
        target=GradeSheetStatus.LOCKED,
        allowed_roles=frozenset({"ADMIN"}),
    ),
}


def resolve_transition(
    current_status: GradeSheetStatus,
    action: SheetAction,
    actor_role: str,
    reason: str | None = None,
) -> GradeSheetStatus:
    """Valide et retourne le nouvel état d'une fiche, ou lève InvalidStateTransitionError."""
    rule = _TRANSITIONS.get((current_status, action))
    if rule is None:
        raise InvalidStateTransitionError(
            f"Transition interdite : action {action.value} impossible depuis l'état {current_status.value}."
        )

    role = actor_role.upper()
    if role not in rule.allowed_roles:
        raise InvalidStateTransitionError(
            f"Rôle {actor_role} non autorisé pour l'action {action.value} depuis {current_status.value}."
        )

    if rule.requires_reason and (reason is None or not reason.strip()):
        raise InvalidStateTransitionError(
            f"Un motif (reason) est obligatoire pour l'action {action.value}."
        )

    return rule.target