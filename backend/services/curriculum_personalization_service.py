"""Create and safely reuse private, level-specific curriculum lessons."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from backend.ai.lesson_generator import LessonOutputValidationError, generate_lesson_content
from backend.database import repositories
from backend.database.models import Concept, LearningHistory, Lesson, LessonConcept
from backend.schemas.lesson import GeminiLessonContent
from backend.services.curriculum_service import (
    GlobalLessonContentError,
    curriculum_progress_identity,
    resolve_global_lesson_content,
)
from backend.services.lesson_service import LessonPersistenceError, _normalize_concept_name
from backend.utils.files import get_lesson_directory
from backend.utils.ids import generate_concept_id, generate_history_id, generate_lesson_id
from backend.utils.json_utils import serialize_json, write_json
from backend.utils.validators import validate_identifier, validate_level


class CurriculumPersonalizationError(Exception):
    """A safe, HTTP-mappable personalization failure."""

    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code


def _error(status: int, code: str, message: str):
    return CurriculumPersonalizationError(status, code, message)


def _resolve_source(db: Session, curriculum_lesson_id: str) -> Lesson:
    try:
        validate_identifier(curriculum_lesson_id, "LES")
    except (TypeError, ValueError):
        raise _error(400, "INVALID_INPUT", "A valid curriculum lesson ID is required.") from None
    source = repositories.get_lesson(db, curriculum_lesson_id)
    if source is None:
        raise _error(404, "CURRICULUM_LESSON_NOT_FOUND", "The curriculum lesson was not found.")
    path = repositories.get_learning_path(db, source.learning_path_id) if source.learning_path_id else None
    is_curriculum_item = bool(
        source.student_id is None
        and source.level is None
        and source.lesson_json is None
        and path is not None
        and path.student_id is None
        and path.path_type == "PREDEFINED"
        and any(item.lesson_id == source.lesson_id for item in repositories.get_learning_path_items(db, path.learning_path_id))
    )
    if not is_curriculum_item:
        raise _error(404, "CURRICULUM_LESSON_NOT_FOUND", "The curriculum lesson was not found.")
    return source


def _validated_content(value: object, source: Lesson, level: int) -> GeminiLessonContent:
    try:
        content = GeminiLessonContent.model_validate(value, strict=True)
    except (ValidationError, TypeError, ValueError):
        raise LessonOutputValidationError("schema_validation") from None
    if content.topic != source.topic or content.level != level:
        raise LessonOutputValidationError("semantic_validation")
    names = [_normalize_concept_name(item.name) for item in content.concepts]
    if any(not name for name in names) or len(names) != len(set(names)):
        raise LessonOutputValidationError("semantic_validation")
    serialize_json(content.model_dump(mode="json"))
    return content


def _validate_existing(db: Session, lesson: Lesson, source: Lesson, student_id: str, level: int) -> Lesson:
    identity = curriculum_progress_identity(db, lesson, student_id)
    if (lesson.source_curriculum_lesson_id != source.lesson_id or lesson.level != level
            or identity is None or identity.lesson_id != source.lesson_id):
        raise _error(409, "CURRICULUM_CONTENT_UNAVAILABLE", "Saved lesson content is unavailable or inconsistent.")
    return lesson


def _cleanup(path: Path | None) -> None:
    if path is not None and path.exists():
        shutil.rmtree(path)


def _existing(db: Session, source: Lesson, student_id: str, level: int):
    lesson = repositories.get_student_curriculum_derivative(db, student_id, source.lesson_id, level)
    return _validate_existing(db, lesson, source, student_id, level) if lesson is not None else None


def personalize_curriculum_lesson(
    db: Session, student_id: str, curriculum_lesson_id: str, level: int
) -> dict:
    """Return an existing valid derivative or create one without mutating its source."""
    try:
        validate_identifier(student_id, "STU")
        validate_level(level)
    except (TypeError, ValueError):
        raise _error(400, "INVALID_INPUT", "A valid student and learning level are required.") from None
    student = repositories.get_student(db, student_id)
    if student is None or not student.is_active:
        raise _error(401, "UNAUTHORIZED", "Authentication is required.")
    source = _resolve_source(db, curriculum_lesson_id)
    try:
        existing = _existing(db, source, student_id, level)
    except SQLAlchemyError:
        raise _error(500, "DATABASE_ERROR", "The saved lesson could not be checked.") from None
    if existing is not None:
        return {"lesson": existing, "source_curriculum_lesson_id": source.lesson_id, "reused_existing": True}

    # Use an exact, validated curator entry when available. Only an explicit
    # coverage miss falls through to the normal Groq-first lesson generator.
    try:
        curated, _content_version = resolve_global_lesson_content(db, source.lesson_id, level)
    except GlobalLessonContentError as exc:
        if not exc.missing_content:
            raise _error(503, "CURRICULUM_CONTENT_UNAVAILABLE", "Validated curriculum content is unavailable.") from None
        curated = None
    if curated is None:
        generated = generate_lesson_content(student_id, source.topic, level, None, None)
        content = _validated_content(generated, source, level)
    else:
        content = _validated_content(curated, source, level)

    lesson_id = generate_lesson_id()
    target = get_lesson_directory(student_id, lesson_id)
    lesson_root = target.parent
    stage: Path | None = None
    published = False
    try:
        lesson_root.mkdir(parents=True, exist_ok=True)
        if target.exists():
            raise LessonPersistenceError("The lesson output path already exists.")
        stage = Path(tempfile.mkdtemp(prefix=f".{lesson_id}.", dir=lesson_root))
        source_input = {"source_curriculum_lesson_id": source.lesson_id, "level": level}
        lesson_json = content.model_dump(mode="json")
        write_json(stage / "input.json", source_input)
        write_json(stage / "lesson.json", lesson_json)
        now = datetime.now(timezone.utc)

        if db.in_transaction():
            db.rollback()
        if db.get_bind().dialect.name != "sqlite":
            raise LessonPersistenceError("Curriculum personalization requires SQLite transaction locking.")
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")
        # Another request may have finished while this request generated. Reuse
        # its verified row and discard only this request's private staging dir.
        winner = _existing(db, source, student_id, level)
        if winner is not None:
            db.rollback()
            _cleanup(stage)
            stage = None
            return {"lesson": winner, "source_curriculum_lesson_id": source.lesson_id, "reused_existing": True}

        concept_rows: list[tuple[Concept, float]] = []
        for proposed in content.concepts:
            normalized = _normalize_concept_name(proposed.name)
            concept = repositories.get_concept_by_name(db, normalized)
            if concept is None:
                concept = repositories.create_concept(db, Concept(
                    concept_id=generate_concept_id(), name=normalized,
                    description=proposed.description, difficulty=proposed.difficulty,
                    created_at=now, updated_at=now,
                ))
            concept_rows.append((concept, proposed.importance))

        lesson = repositories.create_lesson(db, Lesson(
            lesson_id=lesson_id,
            learning_path_id=None,
            student_id=student_id,
            source_curriculum_lesson_id=source.lesson_id,
            topic=source.topic,
            level=level,
            title=content.title,
            objective=content.objective,
            original_input=serialize_json(source_input),
            notes=None,
            lesson_json=serialize_json(lesson_json),
            status="GENERATED",
            created_at=now,
            updated_at=now,
        ))
        for concept, importance in concept_rows:
            repositories.create_lesson_concept(db, LessonConcept(
                lesson_id=lesson_id, concept_id=concept.concept_id, importance=importance,
            ))
        repositories.create_history_event(db, LearningHistory(
            history_id=generate_history_id(),
            student_id=student_id,
            event_type="LESSON_CREATED",
            entity_type="LESSON",
            entity_id=lesson_id,
            metadata_json=serialize_json({
                "topic": source.topic, "level": level,
                "source_curriculum_lesson_id": source.lesson_id,
            }),
            created_at=now,
        ))
        os.replace(stage, target)
        stage = None
        published = True
        db.commit()
        return {"lesson": lesson, "source_curriculum_lesson_id": source.lesson_id, "reused_existing": False}
    except CurriculumPersonalizationError as exc:
        db.rollback()
        try:
            _cleanup(stage)
        except OSError as cleanup_error:
            raise LessonPersistenceError(
                "Curriculum lesson persistence failed; staging cleanup was incomplete.",
                cleanup_errors=(cleanup_error,),
            ) from exc
        raise
    except Exception as exc:
        db.rollback()
        # A commit can report an error after SQLite committed. Preserve files if
        # the row is observable; never remove a directory with unknown ownership.
        committed = None
        if published:
            try:
                committed = db.get(Lesson, lesson_id)
            except SQLAlchemyError:
                committed = None
        if isinstance(committed, Lesson):
            return {"lesson": committed, "source_curriculum_lesson_id": source.lesson_id, "reused_existing": False}
        cleanup_errors = []
        for path in (stage, target if published and committed is None else None):
            try:
                _cleanup(path)
            except OSError as cleanup_error:
                cleanup_errors.append(cleanup_error)
        if cleanup_errors:
            raise LessonPersistenceError("Curriculum lesson persistence failed; cleanup was incomplete.", cleanup_errors=tuple(cleanup_errors)) from exc
        if isinstance(exc, (SQLAlchemyError, OSError, IntegrityError)):
            raise LessonPersistenceError from None
        raise
