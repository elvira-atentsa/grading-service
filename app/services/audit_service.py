from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.grading_models import GradeAuditLogModel


class AuditService:
    """Écrit des entrées immuables dans le journal d'audit grade_audit_logs."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def record(
        self,
        sheet_id: UUID,
        actor_id: str,
        actor_role: str,
        action: str,
        old_value: dict[str, Any] | None = None,
        new_value: dict[str, Any] | None = None,
        reason: str | None = None,
    ) -> GradeAuditLogModel:
        entry = GradeAuditLogModel(
            sheet_id=sheet_id,
            actor_id=actor_id,
            actor_role=actor_role.upper(),
            action=action,
            old_value=old_value,
            new_value=new_value,
            reason=reason,
        )
        self._session.add(entry)
        return entry