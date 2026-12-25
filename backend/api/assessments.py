"""Authenticated assessment, attempt, result, and history routes."""
from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.api.dependencies import get_current_student_id, get_db, require_student_access
from backend.schemas.assessment import AssessmentCreationRequest, SubmitAttemptRequest
from backend.services.assessment_service import (
    AssessmentWorkflowError,
    create_assessment,
    create_attempt,
    get_assessment,
    get_assessment_history,
    get_attempt,
    submit_attempt,
)

router = APIRouter(tags=["assessments"])


def _raise_http(error: AssessmentWorkflowError):
    raise HTTPException(
        status_code=error.status_code,
        detail={"code": error.code, "message": str(error)},
    ) from None


@router.post("/lessons/{lesson_id}/assessment", status_code=201)
def create_assessment_route(
    lesson_id: str,
    payload: AssessmentCreationRequest | None = Body(default=None),
    db: Session = Depends(get_db),
    student_id: str = Depends(get_current_student_id),
):
    try:
        assessment = create_assessment(db, lesson_id, student_id, payload.level if payload else None)
        return {"success": True, "data": {
            "assessment_id": assessment.assessment_id,
            "lesson_id": assessment.lesson_id,
            "student_id": assessment.student_id,
            "title": assessment.title,
            "instructions": assessment.instructions,
            "total_questions": assessment.total_questions,
            "status": assessment.status,
        }, "error": None}
    except AssessmentWorkflowError as exc:
        _raise_http(exc)
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(status_code=500, detail={"code": "DATABASE_ERROR", "message": "The assessment could not be saved."}) from None


@router.get("/assessments/{assessment_id}")
def get_assessment_route(
    assessment_id: str,
    db: Session = Depends(get_db),
    student_id: str = Depends(get_current_student_id),
):
    try:
        return {"success": True, "data": get_assessment(db, student_id, assessment_id), "error": None}
    except AssessmentWorkflowError as exc:
        _raise_http(exc)


@router.post("/assessments/{assessment_id}/attempts", status_code=201)
def create_attempt_route(
    assessment_id: str,
    db: Session = Depends(get_db),
    student_id: str = Depends(get_current_student_id),
):
    try:
        attempt = create_attempt(db, student_id, assessment_id)
        return {"success": True, "data": {
            "attempt_id": attempt.attempt_id,
            "assessment_id": attempt.assessment_id,
            "student_id": attempt.student_id,
            "attempt_number": attempt.attempt_number,
            "status": attempt.status,
        }, "error": None}
    except AssessmentWorkflowError as exc:
        _raise_http(exc)


@router.post("/attempts/{attempt_id}/submit")
def submit_attempt_route(
    attempt_id: str,
    payload: SubmitAttemptRequest,
    db: Session = Depends(get_db),
    student_id: str = Depends(get_current_student_id),
):
    try:
        result = submit_attempt(db, student_id, attempt_id, [item.model_dump() for item in payload.answers])
        return {"success": True, "data": result["attempt"], "error": None}
    except AssessmentWorkflowError as exc:
        _raise_http(exc)


@router.get("/attempts/{attempt_id}")
def get_attempt_route(
    attempt_id: str,
    db: Session = Depends(get_db),
    student_id: str = Depends(get_current_student_id),
):
    try:
        return {"success": True, "data": get_attempt(db, student_id, attempt_id), "error": None}
    except AssessmentWorkflowError as exc:
        _raise_http(exc)


@router.get("/students/{requested_student_id}/assessments/history")
def get_assessment_history_route(
    requested_student_id: str,
    db: Session = Depends(get_db),
    student_id: str = Depends(get_current_student_id),
):
    require_student_access(student_id, requested_student_id)
    return {"success": True, "data": {"attempts": get_assessment_history(db, student_id)}, "error": None}
