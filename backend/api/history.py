"""Authenticated, paginated retrieval of append-only student learning events."""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from backend.api.dependencies import get_current_student_id, get_db, require_student_access
from backend.services.history_service import HistoryError, get_student_history

router = APIRouter(tags=["history"])


@router.get("/students/{requested_student_id}/history")
def get_history_route(
    requested_student_id: str,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    student_id: str = Depends(get_current_student_id),
):
    require_student_access(student_id, requested_student_id)
    try:
        data = get_student_history(db, student_id, limit=limit, offset=offset)
        return {"success": True, "data": data, "error": None}
    except HistoryError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": str(exc)}) from None
