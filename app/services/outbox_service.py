from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.grading_models import OutboxEventModel, ProcessedEventModel

EventPublisher = Callable[[OutboxEventModel], None]
EventHandler = Callable[[dict[str, Any]], None]


@dataclass(frozen=True)
class OutboxDispatchSummary:
    processed: int
    published: int
    failed: int


class OutboxRelayService:
    """Relais de publication des événements Outbox et traitement idempotent entrant."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def dispatch_pending(
        self,
        publisher: EventPublisher,
        batch_size: int = 50,
    ) -> OutboxDispatchSummary:
        stmt = (
            select(OutboxEventModel)
            .where(OutboxEventModel.sent_at.is_(None))
            .order_by(OutboxEventModel.created_at.asc())
            .limit(batch_size)
        )
        events: Sequence[OutboxEventModel] = self._session.scalars(stmt).all()

        published_count = 0
        failed_count = 0

        for event in events:
            try:
                publisher(event)
                event.sent_at = datetime.now(timezone.utc)
                published_count += 1
            except Exception:
                # sent_at reste None : l'événement sera repris au prochain passage
                failed_count += 1

        self._session.commit()
        return OutboxDispatchSummary(
            processed=len(events),
            published=published_count,
            failed=failed_count,
        )

    def handle_incoming_event(
        self,
        event_id: str,
        payload: dict[str, Any],
        handler: EventHandler,
    ) -> bool:
        """Exécute `handler` une seule fois pour un `event_id` donné.

        Retourne `True` si l'événement a été traité, `False` s'il était déjà traité.
        """
        already_processed = self._session.scalar(
            select(ProcessedEventModel).where(ProcessedEventModel.event_id == event_id)
        )
        if already_processed is not None:
            return False

        handler(payload)
        self._session.add(
            ProcessedEventModel(
                event_id=event_id,
                processed_at=datetime.now(timezone.utc),
            )
        )
        self._session.commit()
        return True