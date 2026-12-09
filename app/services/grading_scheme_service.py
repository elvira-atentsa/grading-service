from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from app.domain.entities.grading_scheme import GradingScheme, InvalidSchemeError, UEType
from app.domain.states import GradeSheetStatus
from app.domain.value_objects import Weight
from app.repositories.interfaces.grade_sheet_repository import IGradeSheetReader
from app.repositories.interfaces.scheme_repository import ISchemeRepository


class ForbiddenActionError(Exception):
    """Levée lorsque l'acteur n'a pas le rôle requis."""


class SchemeNotFoundError(Exception):
    """Levée lorsqu'aucun barème n'existe pour l'UE."""


class SchemeLockedError(Exception):
    """Levée lorsqu'on tente de modifier un barème dont des notes sont déjà publiées/verrouillées."""


class GradingSchemeService:
    """Cas d'usage UC1 : consultation et définition du barème d'une UE."""

    def __init__(
        self,
        session: Session,
        scheme_repo: ISchemeRepository,
        sheet_reader: IGradeSheetReader,
    ) -> None:
        self._session = session
        self._scheme_repo = scheme_repo
        self._sheet_reader = sheet_reader

    def get_scheme(self, course_id: UUID) -> GradingScheme:
        scheme = self._scheme_repo.get_by_course_id(course_id)
        if scheme is None:
            raise SchemeNotFoundError(f"Aucun barème trouvé pour l'UE {course_id}.")
        return scheme

    def upsert_scheme(
        self,
        course_id: UUID,
        ue_type: UEType,
        cc_weight_raw: Decimal | int | str,
        tp_weight_raw: Decimal | int | str,
        exam_weight_raw: Decimal | int | str,
        actor_role: str,
        pass_mark: Decimal = Decimal("10.00"),
    ) -> GradingScheme:
        if actor_role.upper() != "ADMIN":
            raise ForbiddenActionError("Seul un ADMINISTRATEUR peut définir ou modifier un barème.")

        published_sheets = self._sheet_reader.list_filtered(
            course_id=course_id,
            status=GradeSheetStatus.PUBLISHED,
            limit=1,
        )
        locked_sheets = self._sheet_reader.list_filtered(
            course_id=course_id,
            status=GradeSheetStatus.LOCKED,
            limit=1,
        )
        if published_sheets or locked_sheets:
            raise SchemeLockedError(
                "Impossible de modifier le barème : des notes sont déjà publiées ou verrouillées pour cette UE."
            )

        scheme = GradingScheme(
            course_id=course_id,
            ue_type=ue_type,
            cc_weight=Weight.from_raw(cc_weight_raw),
            tp_weight=Weight.from_raw(tp_weight_raw),
            exam_weight=Weight.from_raw(exam_weight_raw),
            pass_mark=pass_mark,
            updated_at=datetime.now(timezone.utc),
        )
        scheme.validate()
        self._scheme_repo.save(scheme)
        self._session.commit()
        return scheme