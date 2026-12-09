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

from fastapi import Query

from app.api.schemas import (
    AuditEntryResponse,
    EvaluationResponse,
    GradeSheetDetailResponse,
)
from app.domain.entities.claim import ClaimStatus
from app.domain.states import GradeSheetStatus
from app.services.grade_entry_service import check_teacher_owns_course
from app.api.schemas import LockCourseRequest, LockResponse, OpinionRequest, ReasonRequest
from app.domain.entities.claim import ClaimStateError
from app.api.schemas import BulkEvaluationRequest
from app.services.grade_entry_service import BulkEntry, BulkEntryError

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
            ClaimStateError,
            InvalidStateTransitionError,
            SheetNotEditableError,
        ),
    ):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    if isinstance(exc, (InvalidSchemeError, SubmissionIncompleteError, ValueError)):
        return HTTPException(status_code=422, detail=str(exc))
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

# ---------------------------------------------------------------------------
# Lecture (UC6, barème, audit, réclamations)
# ---------------------------------------------------------------------------

_STUDENT_VISIBLE = {GradeSheetStatus.PUBLISHED, GradeSheetStatus.LOCKED}


def _sheet_detail(sheet: GradeSheet) -> GradeSheetDetailResponse:
    return GradeSheetDetailResponse(
        id=sheet.id,
        student_id=sheet.student_id,
        course_id=sheet.course_id,
        academic_year=sheet.academic_year,
        status=sheet.status,
        average=sheet.average,
        ue_validated=sheet.ue_validated,
        credits_earned=sheet.credits_earned,
        version=sheet.version,
        published_at=sheet.published_at,
        evaluations=[
            EvaluationResponse(
                type=ev.eval_type,
                score=ev.score.value,
                is_absent=ev.score.is_absent,
                entered_by=ev.entered_by,
                entered_at=ev.entered_at,
            )
            for ev in sheet.evaluations.values()
        ],
    )


@router.get("/sheets", response_model=list[GradeSheetResponse])
def list_sheets(
    course_id: UUID | None = None,
    academic_year: str | None = None,
    sheet_status: GradeSheetStatus | None = Query(default=None, alias="status"),
    student_id: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: Session = Depends(get_db_session),
    actor: ActorContext = Depends(get_actor),
) -> list[GradeSheetResponse]:
    services = get_services(session)
    role = actor.actor_role
    try:
        if role == "STUDENT":
            student_id = actor.actor_id
        elif role == "TEACHER":
            if course_id is None:
                raise ValueError("Le paramètre course_id est obligatoire pour un enseignant.")
            check_teacher_owns_course(
                services.course_ref_repo.get(course_id), course_id, role, actor.actor_id
            )
        sheets = services.sheet_repo.list_filtered(
            course_id=course_id,
            academic_year=academic_year,
            status=sheet_status,
            student_id=student_id,
            limit=limit,
            offset=offset,
        )
        if role == "STUDENT":
            sheets = [s for s in sheets if s.status in _STUDENT_VISIBLE]
        return [GradeSheetResponse.model_validate(s) for s in sheets]
    except Exception as exc:
        raise _translate_domain_error(exc) from exc


@router.get("/sheets/{sheet_id}", response_model=GradeSheetDetailResponse)
def get_sheet(
    sheet_id: UUID,
    session: Session = Depends(get_db_session),
    actor: ActorContext = Depends(get_actor),
) -> GradeSheetDetailResponse:
    services = get_services(session)
    role = actor.actor_role
    try:
        sheet = services.sheet_repo.get_by_id(sheet_id)
        if sheet is None:
            raise SheetNotFoundError(f"Fiche introuvable : {sheet_id}.")
        if role == "TEACHER":
            check_teacher_owns_course(
                services.course_ref_repo.get(sheet.course_id), sheet.course_id, role, actor.actor_id
            )
        elif role == "STUDENT":
            if sheet.student_id != actor.actor_id:
                raise ForbiddenActionError("Accès refusé : cette fiche appartient à un autre étudiant.")
            if sheet.status not in _STUDENT_VISIBLE:
                raise ForbiddenActionError("Vos résultats ne sont pas encore publiés.")
        return _sheet_detail(sheet)
    except Exception as exc:
        raise _translate_domain_error(exc) from exc


@router.get("/schemes/{course_id}", response_model=SchemeResponse)
def get_scheme(
    course_id: UUID,
    session: Session = Depends(get_db_session),
    actor: ActorContext = Depends(get_actor),
) -> SchemeResponse:
    services = get_services(session)
    scheme = services.scheme_repo.get_by_course_id(course_id)
    if scheme is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Aucun barème défini pour l'UE {course_id}.",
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


@router.get("/sheets/{sheet_id}/audit", response_model=list[AuditEntryResponse])
def get_sheet_audit(
    sheet_id: UUID,
    session: Session = Depends(get_db_session),
    actor: ActorContext = Depends(get_actor),
) -> list[AuditEntryResponse]:
    if actor.actor_role != "ADMIN":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Seul un administrateur peut consulter l'historique d'une fiche.",
        )
    services = get_services(session)
    if services.sheet_repo.get_by_id(sheet_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Fiche introuvable : {sheet_id}.",
        )
    entries = services.audit_service.list_for_sheet(sheet_id)
    return [AuditEntryResponse.model_validate(e) for e in entries]


@router.get("/claims", response_model=list[ClaimResponse])
def list_claims(
    claim_status: ClaimStatus | None = Query(default=None, alias="status"),
    sheet_id: UUID | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: Session = Depends(get_db_session),
    actor: ActorContext = Depends(get_actor),
) -> list[ClaimResponse]:
    services = get_services(session)
    try:
        claims = services.claim_service.list_claims(
            actor_id=actor.actor_id,
            actor_role=actor.actor_role,
            status=claim_status,
            sheet_id=sheet_id,
            limit=limit,
            offset=offset,
        )
        return [ClaimResponse.model_validate(c) for c in claims]
    except Exception as exc:
        raise _translate_domain_error(exc) from exc
    
# ---------------------------------------------------------------------------
# Workflow administrateur et avis de l'enseignant
# ---------------------------------------------------------------------------

@router.post("/sheets/{sheet_id}/return-for-correction", response_model=GradeSheetResponse)
def return_for_correction(
    sheet_id: UUID,
    payload: ReasonRequest,
    session: Session = Depends(get_db_session),
    actor: ActorContext = Depends(get_actor),
) -> GradeSheetResponse:
    services = get_services(session)
    try:
        sheet = services.workflow_service.return_for_correction(
            sheet_id=sheet_id,
            reason=payload.reason,
            actor_id=actor.actor_id,
            actor_role=actor.actor_role,
        )
        return GradeSheetResponse.model_validate(sheet)
    except Exception as exc:
        raise _translate_domain_error(exc) from exc


@router.post("/sheets/{sheet_id}/reopen", response_model=GradeSheetResponse)
def reopen_sheet(
    sheet_id: UUID,
    payload: ReasonRequest,
    session: Session = Depends(get_db_session),
    actor: ActorContext = Depends(get_actor),
) -> GradeSheetResponse:
    services = get_services(session)
    try:
        sheet = services.workflow_service.reopen_sheet(
            sheet_id=sheet_id,
            reason=payload.reason,
            actor_id=actor.actor_id,
            actor_role=actor.actor_role,
        )
        return GradeSheetResponse.model_validate(sheet)
    except Exception as exc:
        raise _translate_domain_error(exc) from exc


@router.post("/lock", response_model=LockResponse)
def lock_course(
    payload: LockCourseRequest,
    session: Session = Depends(get_db_session),
    actor: ActorContext = Depends(get_actor),
) -> LockResponse:
    services = get_services(session)
    try:
        count = services.workflow_service.lock_course_sheets(
            course_id=payload.course_id,
            academic_year=payload.academic_year,
            actor_id=actor.actor_id,
            actor_role=actor.actor_role,
        )
        if count == 0:
            raise PublicationConflictError("Aucune fiche publiée à verrouiller pour cette UE et cette année.")
        return LockResponse(locked=count)
    except Exception as exc:
        raise _translate_domain_error(exc) from exc


@router.post("/claims/{claim_id}/opinion", response_model=ClaimResponse)
def add_claim_opinion(
    claim_id: UUID,
    payload: OpinionRequest,
    session: Session = Depends(get_db_session),
    actor: ActorContext = Depends(get_actor),
) -> ClaimResponse:
    services = get_services(session)
    try:
        claim = services.claim_service.add_teacher_opinion(
            claim_id=claim_id,
            opinion=payload.opinion,
            actor_id=actor.actor_id,
            actor_role=actor.actor_role,
        )
        return ClaimResponse.model_validate(claim)
    except Exception as exc:
        raise _translate_domain_error(exc) from exc
    
@router.post("/courses/{course_id}/evaluations/bulk", response_model=list[GradeSheetResponse])
def enter_evaluations_bulk(
    course_id: UUID,
    payload: BulkEvaluationRequest,
    session: Session = Depends(get_db_session),
    actor: ActorContext = Depends(get_actor),
) -> list[GradeSheetResponse]:
    services = get_services(session)
    try:
        sheets = services.entry_service.enter_evaluations_bulk(
            course_id=course_id,
            academic_year=payload.academic_year,
            eval_type=payload.eval_type,
            entries=[
                BulkEntry(student_id=e.student_id, raw_score=e.raw_score, is_absent=e.is_absent)
                for e in payload.entries
            ],
            actor_id=actor.actor_id,
            actor_role=actor.actor_role,
        )
        return [GradeSheetResponse.model_validate(s) for s in sheets]
    except BulkEntryError as exc:
        http_exc = _translate_domain_error(exc.cause)
        raise HTTPException(
            status_code=http_exc.status_code,
            detail=f"Étudiant {exc.student_id} : {http_exc.detail}",
        ) from exc
    except Exception as exc:
        raise _translate_domain_error(exc) from exc