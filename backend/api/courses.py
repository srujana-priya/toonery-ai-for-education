"""Read-only course routes."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.api.dependencies import get_db, get_optional_current_student_id
from backend.services.curriculum_service import (
    course_data,
    get_active_course,
    get_course_learning_paths,
    learning_path_data,
    list_courses,
)

router = APIRouter(tags=["courses"])


@router.get("/courses")
def get_courses_route(db: Session = Depends(get_db)):
    return {
        "success": True,
        "data": {"courses": [course_data(course) for course in list_courses(db)]},
        "error": None,
    }


@router.get("/courses/{course_id}")
def get_course_route(
    course_id: str,
    db: Session = Depends(get_db),
    student_id: str | None = Depends(get_optional_current_student_id),
):
    course = get_active_course(db, course_id)
    if course is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "COURSE_NOT_FOUND", "message": "The requested course was not found."},
        )
    paths = get_course_learning_paths(db, course.course_id, student_id)
    return {
        "success": True,
        "data": {
            "course": course_data(course),
            "learning_paths": [learning_path_data(path) for path in paths],
        },
        "error": None,
    }
