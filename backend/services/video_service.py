"""Read-only input resolution for video-generation requests."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone

from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.database import repositories
from backend.database.models import GenerationJob
from backend.schemas.lesson import GeminiLessonContent
from backend.services.curriculum_service import (
    CurriculumAccessDenied,
    GlobalLessonContentError,
    get_accessible_lesson,
    resolve_global_lesson_content,
)
from backend.utils.validators import validate_identifier, validate_level
from backend.utils.ids import generate_generation_job_id


class VideoRequestError(Exception):
    """A safe, HTTP-mappable failure while authorizing/resolving request input."""

    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code


class ActiveVideoJobExists(Exception):
    """An active job already exists for this student and lesson."""

    def __init__(self, generation_job_id: str, status: str):
        super().__init__("An active video job already exists for this lesson.")
        self.generation_job_id = generation_job_id
        self.status = status


class VideoDatabaseError(Exception):
    """A safe database failure while creating a video job."""


class VideoJobNotFound(Exception):
    """A job ID does not identify a persisted video job."""


@dataclass(frozen=True, slots=True)
class ResolvedVideoInput:
    lesson_id: str
    lesson_content: dict
    level: int
    content_version: str | None
    student_notes: str | None = None


def _validated_content(value: object, *, expected_level: int) -> dict:
    try:
        content = GeminiLessonContent.model_validate(value, strict=True)
    except ValidationError:
        raise VideoRequestError(
            503,
            "VIDEO_INPUT_UNAVAILABLE",
            "Validated lesson content is unavailable for video generation.",
        ) from None
    if content.level != expected_level:
        raise VideoRequestError(
            503,
            "VIDEO_INPUT_UNAVAILABLE",
            "Validated lesson content is unavailable for video generation.",
        )
    return content.model_dump(mode="json")


def resolve_video_request(
    db: Session,
    student_id: str,
    lesson_id: str,
    requested_level: int | None = None,
) -> ResolvedVideoInput:
    """Authorize the lesson and resolve content without writing or calling Gemini."""
    try:
        validate_identifier(student_id, "STU")
        validate_identifier(lesson_id, "LES")
        if requested_level is not None:
            validate_level(requested_level)
    except (TypeError, ValueError):
        raise VideoRequestError(400, "INVALID_INPUT", "A valid lesson ID and level are required.") from None

    try:
        lesson = get_accessible_lesson(db, lesson_id, student_id)
    except CurriculumAccessDenied:
        raise VideoRequestError(403, "FORBIDDEN", "The requested lesson is not available.") from None
    if lesson is None:
        raise VideoRequestError(404, "LESSON_NOT_FOUND", "The requested lesson was not found.")

    if lesson.student_id is None:
        if requested_level is None:
            raise VideoRequestError(400, "INVALID_INPUT", "A level is required for a global lesson.")
        try:
            content, content_version = resolve_global_lesson_content(
                db, lesson_id, requested_level
            )
        except GlobalLessonContentError as exc:
            status_code = 400 if exc.code == "INVALID_INPUT" else 503
            raise VideoRequestError(status_code, exc.code, str(exc)) from None
        return ResolvedVideoInput(
            lesson_id=lesson_id,
            lesson_content=_validated_content(content, expected_level=requested_level),
            level=requested_level,
            content_version=content_version,
        )

    if lesson.level is None or lesson.status != "GENERATED" or lesson.lesson_json is None:
        raise VideoRequestError(
            503,
            "VIDEO_INPUT_UNAVAILABLE",
            "Validated lesson content is unavailable for video generation.",
        )
    try:
        stored_level = validate_level(lesson.level)
    except (TypeError, ValueError):
        raise VideoRequestError(
            503,
            "VIDEO_INPUT_UNAVAILABLE",
            "Validated lesson content is unavailable for video generation.",
        ) from None
    if requested_level is not None and requested_level != stored_level:
        raise VideoRequestError(
            400,
            "INVALID_INPUT",
            "The requested level does not match the lesson's stored level.",
        )
    try:
        stored_content = json.loads(lesson.lesson_json)
    except (TypeError, json.JSONDecodeError):
        raise VideoRequestError(
            503,
            "VIDEO_INPUT_UNAVAILABLE",
            "Validated lesson content is unavailable for video generation.",
        ) from None
    return ResolvedVideoInput(
        lesson_id=lesson_id,
        lesson_content=_validated_content(stored_content, expected_level=stored_level),
        level=stored_level,
        content_version=None,
        student_notes=lesson.notes if isinstance(lesson.notes, str) and lesson.notes.strip() else None,
    )


def create_video_generation_job(
    db: Session,
    student_id: str,
    lesson_id: str,
    requested_level: int | None = None,
) -> GenerationJob:
    """Create one QUEUED VIDEO job under a SQLite write reservation.

    The request input is validated before acquiring the write lock and resolved
    again inside the locked transaction. This operation uses the supplied
    Session and commits the serialized check-and-create transaction atomically.
    """
    try:
        resolve_video_request(db, student_id, lesson_id, requested_level)
    except SQLAlchemyError:
        db.rollback()
        raise VideoDatabaseError("The video job could not be created.") from None
    except Exception:
        db.rollback()
        raise

    if db.get_bind().dialect.name != "sqlite":
        db.rollback()
        raise VideoDatabaseError("Video job creation requires SQLite transaction locking.")

    db.rollback()
    try:
        # SQLite serializes competing writers here, before the active-job check.
        db.execute(text("BEGIN IMMEDIATE"))
        resolve_video_request(db, student_id, lesson_id, requested_level)
        active_job = repositories.get_active_video_job(db, student_id, lesson_id)
        if active_job is not None:
            raise ActiveVideoJobExists(
                active_job.generation_job_id, active_job.status
            )

        now = datetime.now(timezone.utc)
        job = GenerationJob(
            generation_job_id=generate_generation_job_id(),
            student_id=student_id,
            lesson_id=lesson_id,
            video_plan_id=None,
            requested_level=requested_level,
            job_type="VIDEO",
            status="QUEUED",
            progress_percent=0.0,
            error_message=None,
            started_at=None,
            completed_at=None,
            created_at=now,
            updated_at=now,
        )
        repositories.create_generation_job(db, job)
        db.commit()
        return job
    except ActiveVideoJobExists:
        db.rollback()
        raise
    except VideoRequestError:
        db.rollback()
        raise
    except SQLAlchemyError:
        db.rollback()
        raise VideoDatabaseError("The video job could not be created.") from None
    except Exception:
        db.rollback()
        raise


def resolve_video_job_input(
    db: Session, generation_job_id: str
) -> ResolvedVideoInput:
    """Recover authorized, validated lesson content from a persisted video job.

    Global lessons require the explicit level stored on the job. Student-owned
    lessons use their persisted level; a stored request level, when present,
    must match it. No title/topic inference is performed.
    """
    try:
        validate_identifier(generation_job_id, "JOB")
    except (TypeError, ValueError):
        raise VideoJobNotFound from None
    try:
        job = repositories.get_generation_job(db, generation_job_id)
    except SQLAlchemyError:
        raise VideoDatabaseError("The video job input could not be retrieved.") from None
    if job is None or job.job_type != "VIDEO":
        raise VideoJobNotFound

    if job.requested_level is not None:
        try:
            validate_level(job.requested_level)
        except (TypeError, ValueError):
            raise VideoRequestError(
                503,
                "VIDEO_INPUT_UNAVAILABLE",
                "Persisted video-job input is unavailable.",
            ) from None

    try:
        return resolve_video_request(
            db,
            job.student_id,
            job.lesson_id,
            job.requested_level,
        )
    except VideoRequestError as exc:
        if exc.code == "FORBIDDEN":
            raise
        raise VideoRequestError(
            503,
            "VIDEO_INPUT_UNAVAILABLE",
            "Persisted video-job input is unavailable.",
        ) from None
    except SQLAlchemyError:
        raise VideoDatabaseError("The video job input could not be resolved.") from None


def get_owned_generation_job(
    db: Session, student_id: str, generation_job_id: str
) -> GenerationJob:
    try:
        validate_identifier(student_id, "STU")
        validate_identifier(generation_job_id, "JOB")
    except (TypeError, ValueError):
        raise VideoRequestError(400, "INVALID_INPUT", "A valid generation job ID is required.") from None
    try:
        job = repositories.get_generation_job(db, generation_job_id)
    except SQLAlchemyError:
        raise VideoDatabaseError("The video job could not be retrieved.") from None
    if job is None or job.job_type != "VIDEO":
        raise VideoJobNotFound
    if job.student_id != student_id:
        raise VideoRequestError(403, "FORBIDDEN", "The requested job is not available.")
    return job
