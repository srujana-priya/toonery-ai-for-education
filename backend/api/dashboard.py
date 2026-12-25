"""Authenticated aggregate student dashboard route."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.api.dependencies import get_current_student_id, get_db, require_student_access
from backend.schemas.dashboard import DashboardData
from backend.services.dashboard_service import DashboardError, get_student_dashboard
from backend.utils.validators import validate_identifier

router = APIRouter(tags=["dashboard"])


@router.get("/students/{requested_student_id}/dashboard")
def get_dashboard_route(
    requested_student_id: str,
    db: Session = Depends(get_db),
    student_id: str = Depends(get_current_student_id),
):
    try:
        validate_identifier(requested_student_id, "STU")
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail={"code": "INVALID_INPUT", "message": "A valid student ID is required."}) from None
    require_student_access(student_id, requested_student_id)
    try:
        data = DashboardData.model_validate(
            get_student_dashboard(db, student_id)
        ).model_dump(mode="json")
        return {"success": True, "data": data, "error": None}
    except DashboardError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": str(exc)}) from None
