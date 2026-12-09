from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.domain.entities.claim import ClaimStatus
from app.domain.entities.evaluation import EvaluationType
from app.domain.entities.grading_scheme import UEType
from app.domain.states import GradeSheetStatus


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class GradingSchemeModel(Base):
    __tablename__ = "grading_schemes"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    course_id: Mapped[UUID] = mapped_column(Uuid, unique=True, nullable=False, index=True)
    ue_type: Mapped[UEType] = mapped_column(SAEnum(UEType, native_enum=False), nullable=False)
    cc_weight: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    tp_weight: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    exam_weight: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    pass_mark: Mapped[Decimal] = mapped_column(Numeric(4, 2), nullable=False, default=Decimal("10.00"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)


class GradeSheetModel(Base):
    __tablename__ = "grade_sheets"
    __table_args__ = (
        UniqueConstraint("student_id", "course_id", "academic_year", name="uq_sheet_student_course_year"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    student_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    course_id: Mapped[UUID] = mapped_column(Uuid, nullable=False, index=True)
    academic_year: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    status: Mapped[GradeSheetStatus] = mapped_column(
        SAEnum(GradeSheetStatus, native_enum=False),
        nullable=False,
        default=GradeSheetStatus.OPEN,
    )
    average: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    ue_validated: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    credits_earned: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)

    evaluations: Mapped[list[EvaluationModel]] = relationship(
        back_populates="sheet",
        cascade="all, delete-orphan",
    )
    claims: Mapped[list[ClaimModel]] = relationship(
        back_populates="sheet",
        cascade="all, delete-orphan",
    )


class EvaluationModel(Base):
    __tablename__ = "evaluations"
    __table_args__ = (
        UniqueConstraint("sheet_id", "eval_type", name="uq_evaluation_sheet_type"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    sheet_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("grade_sheets.id", ondelete="CASCADE"), nullable=False, index=True)
    eval_type: Mapped[EvaluationType] = mapped_column(SAEnum(EvaluationType, native_enum=False), nullable=False)
    score: Mapped[Decimal | None] = mapped_column(Numeric(4, 2), nullable=True)
    is_absent: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    entered_by: Mapped[str] = mapped_column(String(100), nullable=False)
    entered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    sheet: Mapped[GradeSheetModel] = relationship(back_populates="evaluations")


class ClaimModel(Base):
    __tablename__ = "claims"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    sheet_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("grade_sheets.id", ondelete="CASCADE"), nullable=False, index=True)
    student_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[ClaimStatus] = mapped_column(
        SAEnum(ClaimStatus, native_enum=False),
        nullable=False,
        default=ClaimStatus.SUBMITTED,
    )
    teacher_opinion: Mapped[str | None] = mapped_column(Text, nullable=True)
    decision_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    sheet: Mapped[GradeSheetModel] = relationship(back_populates="claims")


class TranscriptModel(Base):
    __tablename__ = "transcripts"
    __table_args__ = (
        UniqueConstraint("student_id", "academic_year", name="uq_transcript_student_year"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    student_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    academic_year: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    content: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    total_credits: Mapped[int] = mapped_column(Integer, nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class GradeAuditLogModel(Base):
    __tablename__ = "grade_audit_logs"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    sheet_id: Mapped[UUID] = mapped_column(Uuid, nullable=False, index=True)
    actor_id: Mapped[str] = mapped_column(String(100), nullable=False)
    actor_role: Mapped[str] = mapped_column(String(30), nullable=False)
    action: Mapped[str] = mapped_column(String(60), nullable=False)
    old_value: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    new_value: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class CourseRefModel(Base):
    __tablename__ = "course_refs"

    course_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    code: Mapped[str] = mapped_column(String(30), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    credits: Mapped[int] = mapped_column(Integer, nullable=False)
    teacher_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="ACTIVE")
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class ProcessedEventModel(Base):
    __tablename__ = "processed_events"

    event_id: Mapped[str] = mapped_column(String(120), primary_key=True)
    processed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class OutboxEventModel(Base):
    __tablename__ = "outbox_events"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    topic: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    key: Mapped[str] = mapped_column(String(120), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)