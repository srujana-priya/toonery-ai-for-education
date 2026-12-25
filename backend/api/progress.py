"""Authenticated student lesson and aggregate progress routes."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.api.dependencies import get_current_student_id, get_db, require_student_access
from backend.schemas.progress import LessonProgressUpdate
from backend.services.progress_service import (
    ProgressError,
    get_lesson_progress,
    get_student_progress,
    update_lesson_progress,
)

router = APIRouter(tags=["progress"])


def _raise_http(error: ProgressError):
    raise HTTPException(status_code=error.status_code, detail={"code": error.code, "message": str(error)}) from None


@router.get("/students/{requested_student_id}/progress")
def get_progress_route(
    requested_student_id: str,
    db: Session = Depends(get_db),
    student_id: str = Depends(get_current_student_id),
):
    require_student_access(student_id, requested_student_id)
    try:
        return {"success": True, "data": get_student_progress(db, student_id), "error": None}
    except ProgressError as exc:
        _raise_http(exc)


@router.get("/students/{requested_student_id}/lessons/{lesson_id}/progress")
def get_lesson_progress_route(
    requested_student_id: str,
    lesson_id: str,
    db: Session = Depends(get_db),
    student_id: str = Depends(get_current_student_id),
):
    require_student_access(student_id, requested_student_id)
    try:
        return {"success": True, "data": get_lesson_progress(db, student_id, lesson_id), "error": None}
    except ProgressError as exc:
        _raise_http(exc)


@router.put("/students/{requested_student_id}/lessons/{lesson_id}/progress")
def update_lesson_progress_route(
    requested_student_id: str,
    lesson_id: str,
    payload: LessonProgressUpdate,
    db: Session = Depends(get_db),
    student_id: str = Depends(get_current_student_id),
):
    require_student_access(student_id, requested_student_id)
    try:
        data = update_lesson_progress(db, student_id, lesson_id, payload.model_dump())
        return {"success": True, "data": data, "error": None}
    except ProgressError as exc:
        _raise_http(exc)
