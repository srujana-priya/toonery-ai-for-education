"""Authenticated, student-scoped recommendation routes."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.api.dependencies import get_current_student_id, get_db, require_student_access
from backend.schemas.dashboard import RecommendationList
from backend.services.recommendation_service import (
    RecommendationError,
    complete_recommendation,
    get_student_recommendations,
)
from backend.utils.validators import validate_identifier

router = APIRouter(tags=["recommendations"])


@router.get("/students/{requested_student_id}/recommendations")
def get_recommendations_route(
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
        data = RecommendationList.model_validate(
            get_student_recommendations(db, student_id)
        ).model_dump(mode="json")
        return {"success": True, "data": data, "error": None}
    except RecommendationError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": str(exc)}) from None


@router.post("/recommendations/{recommendation_id}/complete")
def complete_recommendation_route(
    recommendation_id: str,
    db: Session = Depends(get_db),
    student_id: str = Depends(get_current_student_id),
):
    try:
        data = complete_recommendation(db, student_id, recommendation_id)
        return {"success": True, "data": data, "error": None}
    except RecommendationError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": str(exc)}) from None
