"""Shared database and signed-session authentication dependencies."""
from fastapi import HTTPException, Request

from backend.database.database import get_db_session
from backend.database.repositories import get_student


def get_db():
    db = get_db_session()
    try:
        yield db
    finally:
        db.close()


def get_current_student_id(request: Request) -> str:
    student_id = request.session.get("student_id")
    if not isinstance(student_id, str) or not student_id.startswith("STU_"):
        raise HTTPException(status_code=401, detail={"code": "UNAUTHORIZED", "message": "Authentication is required."})
    db = get_db_session()
    try:
        student = get_student(db, student_id)
    finally:
        db.close()
    if student is None or not student.is_active:
        request.session.clear()
        raise HTTPException(status_code=401, detail={"code": "UNAUTHORIZED", "message": "Authentication is required."})
    return student_id


def get_optional_current_student_id(request: Request) -> str | None:
    """Return a valid active session identity, if present, for public reads."""
    student_id = request.session.get("student_id")
    if not isinstance(student_id, str) or not student_id.startswith("STU_"):
        return None
    db = get_db_session()
    try:
        student = get_student(db, student_id)
    finally:
        db.close()
    if student is None or not student.is_active:
        request.session.clear()
        return None
    return student_id


def require_student_access(current_student_id: str, requested_student_id: str) -> None:
    if current_student_id != requested_student_id:
        raise HTTPException(status_code=403, detail={"code": "FORBIDDEN", "message": "The requested student resource is not available."})
