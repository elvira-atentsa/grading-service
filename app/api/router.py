from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import ActorContext, get_actor, get_db_session, get_services
from app.repositories.interfaces.course_ref_repository import CourseRef
from app.api.schemas import (
    ClaimCreateRequest,
    ClaimDecisionRequest,
    ClaimResponse,
    EvaluationEnterRequest,
    GradeSheetCreateRequest,
    GradeSheetResponse,
    PublishGradesRequest,
    SchemeResponse,
    SchemeUpsertRequest,
    TranscriptResponse,
    CourseRefResponse,
    CourseRefUpsertRequest,
)
from app.domain.entities.grade_sheet import GradeSheet, SheetNotEditableError
from app.domain.entities.grading_scheme import InvalidSchemeError
from app.domain.states import InvalidStateTransitionError
from app.repositories.implementations.grade_sheet_repository import OptimisticLockError
from app.services.claim_service import ClaimNotEligibleError, ClaimNotFoundError
from app.services.grade_entry_service import (
    NotCourseTeacherError,
    PublicationConflictError,
    SheetNotFoundError,
    CourseRefNotFoundError,
)
from app.services.grading_scheme_service import (
    ForbiddenActionError,
    SchemeLockedError,
    SchemeNotFoundError,
)
from app.services.sheet_workflow_service import SubmissionIncompleteError


router = APIRouter(prefix="/api/v1/grades", tags=["grades"])


def _translate_domain_error(exc: Exception) -> HTTPException:
    if isinstance(exc, (ForbiddenActionError, NotCourseTeacherError)):
        return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    if isinstance(exc, (SheetNotFoundError, SchemeNotFoundError, ClaimNotFoundError)):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(
        exc,
        (
            OptimisticLockError,
            SchemeLockedError,
            PublicationConflictError,
            CourseRefNotFoundError,
            ClaimNotEligibleError,
            InvalidStateTransitionError,
            SheetNotEditableError,
        ),
    ):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    if isinstance(exc, (InvalidSchemeError, SubmissionIncompleteError, ValueError)):
        return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

@router.put("/schemes/{course_id}", response_model=SchemeResponse)
def upsert_scheme(
    course_id: UUID,
    payload: SchemeUpsertRequest,
    session: Session = Depends(get_db_session),
    actor: ActorContext = Depends(get_actor),
) -> SchemeResponse:
    services = get_services(session)
    try:
        scheme = services.scheme_service.upsert_scheme(
            course_id=course_id,
            ue_type=payload.ue_type,
            cc_weight_raw=payload.cc_weight,
            tp_weight_raw=payload.tp_weight,
            exam_weight_raw=payload.exam_weight,
            pass_mark=payload.pass_mark,
            actor_role=actor.actor_role,
        )
        return SchemeResponse(
            id=scheme.id,
            course_id=scheme.course_id,
            ue_type=scheme.ue_type,
            cc_weight=scheme.cc_weight.value,
            tp_weight=scheme.tp_weight.value,
            exam_weight=scheme.exam_weight.value,
            pass_mark=scheme.pass_mark,
            updated_at=scheme.updated_at,
        )
    except Exception as exc:
        raise _translate_domain_error(exc) from exc

@router.put("/course-refs/{course_id}", response_model=CourseRefResponse)
def upsert_course_ref(
    course_id: UUID,
    payload: CourseRefUpsertRequest,
    session: Session = Depends(get_db_session),
    actor: ActorContext = Depends(get_actor),
) -> CourseRefResponse:
    if actor.actor_role != "ADMIN":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Réservé à l'administrateur.")
    services = get_services(session)
    services.course_ref_repo.upsert(CourseRef(course_id=course_id, **payload.model_dump()))
    session.commit()
    return CourseRefResponse(course_id=course_id, **payload.model_dump())

@router.post("/sheets", response_model=GradeSheetResponse, status_code=status.HTTP_201_CREATED)
def create_sheet(
    payload: GradeSheetCreateRequest,
    session: Session = Depends(get_db_session),
    actor: ActorContext = Depends(get_actor),
) -> GradeSheetResponse:
    if actor.actor_role != "ADMIN":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Seul un administrateur peut créer une fiche de notes.",
        )
    services = get_services(session)
    existing = services.sheet_repo.get_by_student_course_year(
        student_id=payload.student_id,
        course_id=payload.course_id,
        academic_year=payload.academic_year,
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Une fiche existe déjà pour cet étudiant, cette UE et cette année académique.",
        )
    sheet = GradeSheet(
        student_id=payload.student_id,
        course_id=payload.course_id,
        academic_year=payload.academic_year,
    )
    services.sheet_repo.add(sheet)
    session.commit()
    return GradeSheetResponse.model_validate(sheet)


@router.post("/sheets/{sheet_id}/evaluations", response_model=GradeSheetResponse)
def enter_evaluation(
    sheet_id: UUID,
    payload: EvaluationEnterRequest,
    session: Session = Depends(get_db_session),
    actor: ActorContext = Depends(get_actor),
) -> GradeSheetResponse:
    services = get_services(session)
    try:
        sheet = services.entry_service.enter_evaluation(
            sheet_id=sheet_id,
            eval_type=payload.eval_type,
            raw_score=payload.raw_score,
            is_absent=payload.is_absent,
            expected_version=payload.expected_version,
            actor_id=actor.actor_id,
            actor_role=actor.actor_role,
        )
        return GradeSheetResponse.model_validate(sheet)
    except Exception as exc:
        raise _translate_domain_error(exc) from exc


@router.post("/sheets/{sheet_id}/submit", response_model=GradeSheetResponse)
def submit_sheet(
    sheet_id: UUID,
    session: Session = Depends(get_db_session),
    actor: ActorContext = Depends(get_actor),
) -> GradeSheetResponse:
    services = get_services(session)
    try:
        sheet = services.workflow_service.submit_sheet(
            sheet_id=sheet_id,
            actor_id=actor.actor_id,
            actor_role=actor.actor_role,
        )
        return GradeSheetResponse.model_validate(sheet)
    except Exception as exc:
        raise _translate_domain_error(exc) from exc


@router.post("/publish", response_model=list[GradeSheetResponse])
def publish_grades(
    payload: PublishGradesRequest,
    session: Session = Depends(get_db_session),
    actor: ActorContext = Depends(get_actor),
) -> list[GradeSheetResponse]:
    services = get_services(session)
    try:
        sheets = services.entry_service.publish_course_grades(
            course_id=payload.course_id,
            academic_year=payload.academic_year,
            actor_id=actor.actor_id,
            actor_role=actor.actor_role,
        )
        return [GradeSheetResponse.model_validate(s) for s in sheets]
    except Exception as exc:
        raise _translate_domain_error(exc) from exc


@router.post("/claims", response_model=ClaimResponse, status_code=status.HTTP_201_CREATED)
def create_claim(
    payload: ClaimCreateRequest,
    session: Session = Depends(get_db_session),
    actor: ActorContext = Depends(get_actor),
) -> ClaimResponse:
    services = get_services(session)
    try:
        claim = services.claim_service.create_claim(
            sheet_id=payload.sheet_id,
            actor_id=actor.actor_id,
            actor_role=actor.actor_role,
            reason=payload.reason,
        )
        return ClaimResponse.model_validate(claim)
    except Exception as exc:
        raise _translate_domain_error(exc) from exc


@router.post("/claims/{claim_id}/decision", response_model=ClaimResponse)
def decide_claim(
    claim_id: UUID,
    payload: ClaimDecisionRequest,
    session: Session = Depends(get_db_session),
    actor: ActorContext = Depends(get_actor),
) -> ClaimResponse:
    services = get_services(session)
    try:
        claim = services.claim_service.decide_claim(
            claim_id=claim_id,
            accepted=payload.accepted,
            decision_reason=payload.decision_reason,
            actor_id=actor.actor_id,
            actor_role=actor.actor_role,
            reopen_reason=payload.reopen_reason,
        )
        return ClaimResponse.model_validate(claim)
    except Exception as exc:
        raise _translate_domain_error(exc) from exc


@router.get("/transcripts/{student_id}", response_model=TranscriptResponse)
def get_transcript(
    student_id: str,
    academic_year: str,
    session: Session = Depends(get_db_session),
    actor: ActorContext = Depends(get_actor),
) -> TranscriptResponse:
    is_admin = actor.actor_role == "ADMIN"
    is_owner = actor.actor_role == "STUDENT" and actor.actor_id == student_id
    if not (is_admin or is_owner):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Accès refusé : un relevé n'est consultable que par l'administrateur ou l'étudiant concerné.",
        )
    services = get_services(session)
    transcript = services.transcript_service.generate_transcript(
        student_id=student_id,
        academic_year=academic_year,
    )
    return TranscriptResponse.model_validate(transcript)