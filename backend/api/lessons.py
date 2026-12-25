"""Lesson generation and read routes."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.ai.groq_client import GroqAPIError, GroqConfigurationError, GroqRateLimitError, GroqTimeoutError
from backend.ai.gemini_client import (
    GeminiAPIError,
    GeminiConfigurationError,
    GeminiRateLimitError,
    GeminiTimeoutError,
)
from backend.api.dependencies import get_current_student_id, get_db, require_student_access
from backend.services.curriculum_service import (
    CurriculumAccessDenied,
    get_accessible_lesson,
    lesson_data,
    list_student_lessons,
)
from backend.schemas.lesson import CurriculumPersonalizationRequest, LessonGenerationRequest, LessonGenerationResponse
from backend.services.lesson_service import (
    LessonOutputValidationError,
    LessonPersistenceError,
    create_lesson,
)
from backend.services.curriculum_personalization_service import (
    CurriculumPersonalizationError,
    personalize_curriculum_lesson,
)

router = APIRouter(tags=["lessons"])


@router.post("/curriculum-lessons/{curriculum_lesson_id}/personalize")
def personalize_curriculum_lesson_route(
    curriculum_lesson_id: str,
    payload: CurriculumPersonalizationRequest,
    db: Session = Depends(get_db),
    student_id: str = Depends(get_current_student_id),
):
    try:
        result = personalize_curriculum_lesson(db, student_id, curriculum_lesson_id, payload.level)
    except CurriculumPersonalizationError as exc:
        db.rollback()
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": str(exc)},
        ) from None
    except LessonOutputValidationError:
        db.rollback()
        raise HTTPException(
            status_code=422,
            detail={"code": "VALIDATION_FAILED", "message": "Generated lesson content did not pass validation."},
        ) from None
    except (
        GeminiConfigurationError, GeminiRateLimitError, GeminiTimeoutError, GeminiAPIError,
        GroqConfigurationError, GroqRateLimitError, GroqTimeoutError, GroqAPIError,
    ):
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail={"code": "AI_GENERATION_FAILED", "message": "Lesson generation is temporarily unavailable."},
        ) from None
    except (SQLAlchemyError, LessonPersistenceError):
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail={"code": "DATABASE_ERROR", "message": "The lesson could not be saved."},
        ) from None
    return {
        "success": True,
        "data": {
            "source_curriculum_lesson_id": result["source_curriculum_lesson_id"],
            "reused_existing": result["reused_existing"],
            "lesson": lesson_data(result["lesson"]),
        },
        "error": None,
    }


@router.post(
    "/lessons/generate",
    response_model=LessonGenerationResponse,
)
def generate_lesson_route(
    payload: LessonGenerationRequest,
    db: Session = Depends(get_db),
    student_id: str = Depends(get_current_student_id),
):
    try:
        lesson = create_lesson(
            db,
            student_id,
            payload.topic,
            payload.level,
            payload.student_input,
            payload.notes,
        )
    except LessonOutputValidationError:
        db.rollback()
        raise HTTPException(
            status_code=422,
            detail={"code": "VALIDATION_FAILED", "message": "Generated lesson content did not pass validation."},
        )
    except (
        GeminiConfigurationError, GeminiRateLimitError, GeminiTimeoutError, GeminiAPIError,
        GroqConfigurationError, GroqRateLimitError, GroqTimeoutError, GroqAPIError,
    ):
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail={"code": "AI_GENERATION_FAILED", "message": "Lesson generation is temporarily unavailable."},
        )
    except (SQLAlchemyError, LessonPersistenceError):
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail={"code": "DATABASE_ERROR", "message": "The lesson could not be saved."},
        )

    return {
        "success": True,
        "data": {
            "lesson_id": lesson.lesson_id,
            "student_id": lesson.student_id,
            "topic": lesson.topic,
            "level": lesson.level,
            "title": lesson.title,
            "objective": lesson.objective,
            "status": lesson.status,
        },
        "error": None,
    }


@router.get("/lessons/{lesson_id}")
def get_lesson_route(
    lesson_id: str,
    db: Session = Depends(get_db),
    student_id: str = Depends(get_current_student_id),
):
    try:
        lesson = get_accessible_lesson(db, lesson_id, student_id)
    except CurriculumAccessDenied:
        raise HTTPException(
            status_code=403,
            detail={"code": "FORBIDDEN", "message": "The requested lesson is not available."},
        )
    if lesson is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "LESSON_NOT_FOUND", "message": "The requested lesson was not found."},
        )
    return {"success": True, "data": {"lesson": lesson_data(lesson)}, "error": None}


@router.get("/students/{student_id}/lessons")
def get_student_lessons_route(
    student_id: str,
    db: Session = Depends(get_db),
    authenticated_student_id: str = Depends(get_current_student_id),
):
    require_student_access(authenticated_student_id, student_id)
    lessons = list_student_lessons(db, authenticated_student_id)
    return {
        "success": True,
        "data": {"lessons": [lesson_data(lesson) for lesson in lessons]},
        "error": None,
    }
