"""Student-scoped progress projections from persisted lesson evidence."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.database import repositories
from backend.database.models import LessonProgress
from backend.services.curriculum_service import curriculum_progress_identity
from backend.utils.ids import generate_progress_id
from backend.utils.validators import validate_identifier, validate_range


class ProgressError(Exception):
    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code


def _error(status: int, code: str, message: str):
    return ProgressError(status, code, message)


def _authorize_lesson(db: Session, student_id: str, lesson_id: str):
    try:
        validate_identifier(student_id, "STU")
        validate_identifier(lesson_id, "LES")
    except (TypeError, ValueError):
        raise _error(400, "INVALID_INPUT", "A valid student and lesson ID are required.") from None
    lesson = repositories.get_lesson(db, lesson_id)
    if lesson is None:
        raise _error(404, "LESSON_NOT_FOUND", "The requested lesson was not found.")
    if lesson.student_id is not None and lesson.student_id != student_id:
        raise _error(403, "FORBIDDEN", "The requested lesson is not available.")
    return lesson


def _assessment_evidence(db: Session, student_id: str, lesson_id: str):
    rows = repositories.get_student_assessment_progress_rows(db, student_id)
    matching = [attempt for assessment, attempt, lesson in rows
                if assessment.lesson_id == lesson_id and attempt is not None]
    completed = [attempt for attempt in matching if attempt.status == "COMPLETED"]
    active = [attempt for attempt in matching if attempt.status == "IN_PROGRESS"]
    return completed, active


def _lesson_projection(db: Session, student_id: str, lesson_id: str) -> dict:
    lesson = _authorize_lesson(db, student_id, lesson_id)
    saved = repositories.get_lesson_progress(db, student_id, lesson_id)
    completed_video = lesson_id in repositories.get_student_completed_video_lesson_ids(db, student_id)
    completed_attempts, active_attempts = _assessment_evidence(db, student_id, lesson_id)
    assessment_completed = bool(completed_attempts)
    video_watched = bool(saved and saved.video_watched and completed_video)
    # Assessment evidence defines lesson completion; watching a video is an
    # optional learning activity and cannot itself mark mastery or completion.
    if assessment_completed:
        status, percent = "COMPLETED", 100.0
    elif video_watched:
        status, percent = "IN_PROGRESS", 50.0
    elif active_attempts:
        status, percent = "IN_PROGRESS", 25.0
    else:
        status, percent = "NOT_STARTED", 0.0
    finished_at = max((item.completed_at for item in completed_attempts if item.completed_at), default=None)
    started_at = saved.started_at if saved else min((item.started_at for item in active_attempts + completed_attempts), default=None)
    updated_at = saved.updated_at if saved else (finished_at or started_at)
    return {
        "lesson_progress_id": saved.lesson_progress_id if saved else None,
        "student_id": student_id,
        "lesson_id": lesson_id,
        "status": status,
        "video_watched": video_watched,
        "video_completed": completed_video,
        "assessment_completed": assessment_completed,
        "progress_percent": percent,
        "started_at": started_at,
        "completed_at": finished_at,
        "updated_at": updated_at,
    }


def _iso(value):
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _serialize_progress(data: dict) -> dict:
    return {key: (_iso(value) if key.endswith("_at") else value) for key, value in data.items()}


def get_lesson_progress(db: Session, student_id: str, lesson_id: str) -> dict:
    return _serialize_progress(_lesson_projection(db, student_id, lesson_id))


def update_lesson_progress(db: Session, student_id: str, lesson_id: str, progress_data: dict) -> dict:
    """Persist a watched event only when a final validated video exists.

    Assessment completion and percentage are always derived from database
    records; client-supplied status/percentage cannot create completion.
    """
    try:
        validate_identifier(student_id, "STU")
        validate_identifier(lesson_id, "LES")
        video_watched = progress_data["video_watched"]
        validate_range(progress_data["progress_percent"], 0, 100, "progress_percent")
        if any(not isinstance(progress_data[key], bool) for key in ("video_completed", "assessment_completed")):
            raise ValueError("progress flags must be booleans")
    except (KeyError, TypeError, ValueError):
        raise _error(400, "INVALID_INPUT", "Progress fields are invalid.") from None
    if not isinstance(video_watched, bool):
        raise _error(400, "INVALID_INPUT", "Progress fields are invalid.")
    try:
        # Serialize the unique-row upsert under SQLite's existing write
        # transaction pattern so repeated playback events cannot create rows.
        if db.in_transaction():
            db.rollback()
        if db.get_bind().dialect.name != "sqlite":
            raise _error(500, "DATABASE_ERROR", "Progress persistence requires SQLite.")
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")
        _authorize_lesson(db, student_id, lesson_id)
        projection = _lesson_projection(db, student_id, lesson_id)
        if (progress_data["video_watched"] or progress_data["video_completed"]) and not projection["video_completed"]:
            raise _error(409, "VIDEO_NOT_COMPLETED", "A completed, validated lesson video is required to record video progress.")
        if progress_data["assessment_completed"] and not projection["assessment_completed"]:
            raise _error(409, "ASSESSMENT_NOT_COMPLETED", "A completed assessment attempt is required to record assessment progress.")
        existing = repositories.get_lesson_progress(db, student_id, lesson_id)
        now = datetime.now(timezone.utc)
        watched = bool((existing and existing.video_watched) or progress_data["video_watched"])
        # A GET remains read-only. This write path is reached by the player
        # after playback ends; no empty NOT_STARTED row is created.
        if existing is None and not watched:
            db.rollback()
            return get_lesson_progress(db, student_id, lesson_id)
        saved = existing or LessonProgress(
            lesson_progress_id=generate_progress_id(), student_id=student_id, lesson_id=lesson_id,
            status=projection["status"], video_watched=False, video_completed=False,
            assessment_completed=False, progress_percent=projection["progress_percent"],
            started_at=now, completed_at=None, updated_at=now,
        )
        saved.video_watched = watched
        saved.video_completed = projection["video_completed"]
        saved.assessment_completed = projection["assessment_completed"]
        saved.status = projection["status"]
        saved.progress_percent = projection["progress_percent"]
        saved.started_at = saved.started_at or now
        saved.completed_at = projection["completed_at"]
        saved.updated_at = now
        if existing is None:
            repositories.create_lesson_progress(db, saved)
        else:
            repositories.update_lesson_progress(db, saved)
        db.commit()
    except ProgressError:
        db.rollback()
        raise
    except SQLAlchemyError:
        db.rollback()
        raise _error(500, "DATABASE_ERROR", "Lesson progress could not be saved.") from None
    return get_lesson_progress(db, student_id, lesson_id)


def get_student_progress(db: Session, student_id: str) -> dict:
    try:
        validate_identifier(student_id, "STU")
    except (TypeError, ValueError):
        raise _error(400, "INVALID_INPUT", "A valid student ID is required.") from None
    lessons = repositories.get_accessible_lessons_for_student(db, student_id)
    accessible_ids = {lesson.lesson_id for lesson in lessons}
    curriculum_ids = {
        identity.lesson_id
        for lesson in lessons
        if (identity := curriculum_progress_identity(db, lesson, student_id)) is not None
    }
    completed_video_ids = repositories.get_student_completed_video_lesson_ids(db, student_id)
    assessment_rows = repositories.get_student_assessment_progress_rows(db, student_id)
    completed_assessment_ids = set()
    for assessment, attempt, lesson in assessment_rows:
        if attempt is None or attempt.status != "COMPLETED":
            continue
        identity = curriculum_progress_identity(db, lesson, student_id)
        if identity is not None:
            completed_assessment_ids.add(identity.lesson_id)
    # A lesson is complete after a persisted successful assessment attempt.
    # Video completion is reported separately because watching is optional.
    completed_lessons = len(curriculum_ids & completed_assessment_ids)
    available_lessons = len(curriculum_ids)
    assessment_ids = {assessment.assessment_id for assessment, _attempt, _lesson in assessment_rows}
    completed_assessments = {
        assessment.assessment_id for assessment, attempt, _lesson in assessment_rows
        if attempt is not None and attempt.status == "COMPLETED"
    }
    completed_attempts = sum(1 for _assessment, attempt, _lesson in assessment_rows if attempt and attempt.status == "COMPLETED")
    in_progress_attempts = sum(1 for _assessment, attempt, _lesson in assessment_rows if attempt and attempt.status == "IN_PROGRESS")
    return {
        "student_id": student_id,
        "completed_lessons": completed_lessons,
        "available_lessons": available_lessons,
        "completion_percent": round(100.0 * completed_lessons / available_lessons, 1) if available_lessons else 0.0,
        "completed_assessments": len(completed_assessments),
        "available_assessments": len(assessment_ids),
        "assessment_completion_percent": round(100.0 * len(completed_assessments) / len(assessment_ids), 1) if assessment_ids else 0.0,
        "completed_attempts": completed_attempts,
        "in_progress_attempts": in_progress_attempts,
        "completed_videos": len(accessible_ids & completed_video_ids),
    }
