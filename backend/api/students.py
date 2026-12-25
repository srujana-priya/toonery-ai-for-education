"""Student routes limited to the authenticated student's safe profile."""
from datetime import timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.api.dependencies import get_current_student_id, get_db
from backend.database.repositories import get_student
from backend.schemas.auth import StudentMeResponse

router = APIRouter(prefix="/students")


def _utc_iso(value) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


@router.get("/me", response_model=StudentMeResponse)
def get_me(student_id: str = Depends(get_current_student_id), db: Session = Depends(get_db)):
    student = get_student(db, student_id)
    if student is None or not student.is_active:
        raise HTTPException(status_code=401, detail={"code": "UNAUTHORIZED", "message": "Authentication is required."})
    return {
        "success": True,
        "data": {"student_id": student.student_id, "name": student.name, "email": student.email, "created_at": _utc_iso(student.created_at)},
        "error": None,
    }
