"""Read-only learning-path routes."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.api.dependencies import (
    get_current_student_id,
    get_db,
    get_optional_current_student_id,
    require_student_access,
)
from backend.services.curriculum_service import (
    CurriculumAccessDenied,
    CurriculumAuthenticationRequired,
    get_learning_path_contents,
    learning_path_data,
    lesson_data,
    list_learning_paths_for_student,
)

router = APIRouter(tags=["learning paths"])


@router.get("/students/{student_id}/learning-paths")
def get_student_learning_paths_route(
    student_id: str,
    db: Session = Depends(get_db),
    authenticated_student_id: str = Depends(get_current_student_id),
):
    require_student_access(authenticated_student_id, student_id)
    paths = list_learning_paths_for_student(db, authenticated_student_id)
    return {
        "success": True,
        "data": {"learning_paths": [learning_path_data(path) for path in paths]},
        "error": None,
    }


@router.get("/learning-paths/{learning_path_id}")
def get_learning_path_route(
    learning_path_id: str,
    db: Session = Depends(get_db),
    student_id: str | None = Depends(get_optional_current_student_id),
):
    try:
        result = get_learning_path_contents(db, learning_path_id, student_id)
    except CurriculumAuthenticationRequired:
        raise HTTPException(
            status_code=401,
            detail={"code": "UNAUTHORIZED", "message": "Authentication is required for this learning path."},
        )
    except CurriculumAccessDenied:
        raise HTTPException(
            status_code=403,
            detail={"code": "FORBIDDEN", "message": "The requested learning path is not available."},
        )
    if result is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "NOT_FOUND", "message": "The requested learning path was not found."},
        )
    path, contents = result
    return {
        "success": True,
        "data": {
            "learning_path": learning_path_data(path),
            "items": [
                {
                    "learning_path_item_id": item.learning_path_item_id,
                    "sequence_number": item.sequence_number,
                    "is_required": item.is_required,
                    "lesson": lesson_data(lesson),
                }
                for item, lesson in contents
            ],
        },
        "error": None,
    }
