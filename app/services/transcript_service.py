from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.entities.transcript import Transcript
from app.domain.states import GradeSheetStatus
from app.models.grading_models import TranscriptModel
from app.repositories.interfaces.grade_sheet_repository import IGradeSheetReader


class TranscriptService:
    """Génération d'un relevé de notes figé à partir des fiches publiées/verrouillées."""

    def __init__(self, session: Session, sheet_reader: IGradeSheetReader) -> None:
        self._session = session
        self._sheet_reader = sheet_reader

    def generate_transcript(self, student_id: str, academic_year: str) -> Transcript:
        sheets = self._sheet_reader.list_filtered(
            student_id=student_id,
            academic_year=academic_year,
            limit=200,
        )
        official_sheets = [
            s for s in sheets if s.status in {GradeSheetStatus.PUBLISHED, GradeSheetStatus.LOCKED}
        ]

        courses_payload = [
            {
                "course_id": str(s.course_id),
                "status": s.status.value,
                "average": str(s.average) if s.average is not None else None,
                "ue_validated": bool(s.ue_validated),
                "credits_earned": s.credits_earned,
            }
            for s in official_sheets
        ]
        total_credits = sum(s.credits_earned for s in official_sheets)

        existing = self._session.scalar(
            select(TranscriptModel).where(
                TranscriptModel.student_id == student_id,
                TranscriptModel.academic_year == academic_year,
            )
        )
        if existing is None:
            transcript = Transcript(
                student_id=student_id,
                academic_year=academic_year,
                content={"courses": courses_payload},
                total_credits=total_credits,
            )
            self._session.add(
                TranscriptModel(
                    id=transcript.id,
                    student_id=transcript.student_id,
                    academic_year=transcript.academic_year,
                    content=transcript.content,
                    total_credits=transcript.total_credits,
                    generated_at=transcript.generated_at,
                )
            )
        else:
            existing.content = {"courses": courses_payload}
            existing.total_credits = total_credits
            transcript = Transcript(
                id=existing.id,
                student_id=existing.student_id,
                academic_year=existing.academic_year,
                content=existing.content,
                total_credits=existing.total_credits,
                generated_at=existing.generated_at,
            )

        self._session.commit()
        return transcript