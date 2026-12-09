from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.domain.entities.claim import ClaimStatus
from app.domain.entities.evaluation import EvaluationType
from app.domain.entities.grading_scheme import UEType
from app.domain.states import GradeSheetStatus


class SchemeUpsertRequest(BaseModel):
    ue_type: UEType
    cc_weight: Decimal = Field(ge=Decimal("0"), le=Decimal("100"))
    tp_weight: Decimal = Field(ge=Decimal("0"), le=Decimal("100"))
    exam_weight: Decimal = Field(ge=Decimal("0"), le=Decimal("100"))
    pass_mark: Decimal = Field(default=Decimal("10.00"), ge=Decimal("0"), le=Decimal("20"))


class SchemeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    course_id: UUID
    ue_type: UEType
    cc_weight: Decimal
    tp_weight: Decimal
    exam_weight: Decimal
    pass_mark: Decimal
    updated_at: datetime


class GradeSheetCreateRequest(BaseModel):
    student_id: str = Field(min_length=1, max_length=100)
    course_id: UUID
    academic_year: str = Field(min_length=4, max_length=20)


class GradeSheetResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    student_id: str
    course_id: UUID
    academic_year: str
    status: GradeSheetStatus
    average: Decimal | None
    ue_validated: bool | None
    credits_earned: int
    version: int


class EvaluationEnterRequest(BaseModel):
    eval_type: EvaluationType
    raw_score: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("20"))
    is_absent: bool = False
    expected_version: int = Field(ge=1)


class PublishGradesRequest(BaseModel):
    course_id: UUID
    academic_year: str = Field(min_length=4, max_length=20)


class ClaimCreateRequest(BaseModel):
    sheet_id: UUID
    reason: str = Field(min_length=5)


class ClaimDecisionRequest(BaseModel):
    accepted: bool
    decision_reason: str = Field(min_length=3)
    reopen_reason: str | None = None


class ClaimResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    sheet_id: UUID
    student_id: str
    reason: str
    teacher_opinion: str | None = None
    status: ClaimStatus
    decision_reason: str | None
    decided_by: str | None


class TranscriptResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    student_id: str
    academic_year: str
    total_credits: int
    content: dict
    
class CourseRefUpsertRequest(BaseModel):
    code: str = Field(min_length=1, max_length=30)
    title: str = Field(min_length=1, max_length=200)
    credits: int = Field(ge=1)
    teacher_id: str = Field(min_length=1, max_length=100)
    status: str = "ACTIVE"


class CourseRefResponse(CourseRefUpsertRequest):
    course_id: UUID
    
class EvaluationResponse(BaseModel):
    type: EvaluationType
    score: Decimal | None
    is_absent: bool
    entered_by: str
    entered_at: datetime


class GradeSheetDetailResponse(GradeSheetResponse):
    published_at: datetime | None = None
    evaluations: list[EvaluationResponse] = Field(default_factory=list)


class AuditEntryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    sheet_id: UUID
    actor_id: str
    actor_role: str
    action: str
    old_value: dict | None
    new_value: dict | None
    reason: str | None
    created_at: datetime
    
class ReasonRequest(BaseModel):
    reason: str = Field(min_length=3)


class OpinionRequest(BaseModel):
    opinion: str = Field(min_length=3)


class LockCourseRequest(BaseModel):
    course_id: UUID
    academic_year: str = Field(min_length=4, max_length=20)


class LockResponse(BaseModel):
    locked: int
    
class BulkEntryItem(BaseModel):
    student_id: str = Field(min_length=1, max_length=100)
    raw_score: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("20"))
    is_absent: bool = False


class BulkEvaluationRequest(BaseModel):
    academic_year: str = Field(min_length=4, max_length=20)
    eval_type: EvaluationType
    entries: list[BulkEntryItem] = Field(min_length=1, max_length=500)