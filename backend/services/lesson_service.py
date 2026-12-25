"""Transactional orchestration for authenticated student lesson generation."""
from __future__ import annotations

import os
import shutil
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError, OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session

from backend.ai.lesson_generator import (
    LessonOutputValidationError,
    generate_lesson_content,
)
from backend.database import repositories
from backend.database.models import Concept, LearningHistory, Lesson, LessonConcept
from backend.schemas.lesson import GeminiLessonContent, LessonGenerationRequest
from backend.utils.files import get_lesson_directory, get_student_directory
from backend.utils.ids import generate_concept_id, generate_history_id, generate_lesson_id
from backend.utils.json_utils import serialize_json, write_json


class LessonPersistenceError(Exception):
    """Raised for safe filesystem or database persistence failures."""

    def __init__(self, message: str = "Lesson persistence failed", *, cleanup_errors: tuple[OSError, ...] = ()) -> None:
        super().__init__(message)
        # Keep cleanup failures available to internal diagnostics without
        # replacing the persistence exception as the primary cause.
        self.cleanup_errors = cleanup_errors


def _normalize_concept_name(name: str) -> str:
    return " ".join(name.strip().lower().split())


def _validated_content(value: dict, request: LessonGenerationRequest) -> GeminiLessonContent:
    try:
        content = GeminiLessonContent.model_validate(value)
    except ValidationError:
        raise LessonOutputValidationError from None
    if content.topic != request.topic or content.level != request.level:
        raise LessonOutputValidationError

    seen_names: set[str] = set()
    for concept in content.concepts:
        normalized = _normalize_concept_name(concept.name)
        if not normalized or normalized in seen_names:
            raise LessonOutputValidationError
        seen_names.add(normalized)
    return content


def _cleanup(path: Path | None) -> None:
    if path is None:
        return
    if path.exists():
        shutil.rmtree(path)


def _persist_lesson_transaction(
    db: Session,
    student_id: str,
    request: LessonGenerationRequest,
    content: GeminiLessonContent,
    lesson_id: str,
    now: datetime,
    stage_directory: Path,
    target_directory: Path,
    state: dict,
) -> Lesson:
    with db.begin():
        concepts: list[tuple[Concept, float]] = []
        for proposed in content.concepts:
            normalized_name = _normalize_concept_name(proposed.name)
            concept = repositories.get_concept_by_name(db, normalized_name)
            if concept is None:
                # Persist the exact lookup key so the existing UNIQUE(name)
                # constraint also protects normalized names across processes.
                state["creating_concept_name"] = normalized_name
                concept = repositories.create_concept(
                    db,
                    Concept(
                        concept_id=generate_concept_id(),
                        name=normalized_name,
                        description=proposed.description,
                        difficulty=proposed.difficulty,
                        created_at=now,
                        updated_at=now,
                    ),
                )
                state["creating_concept_name"] = None
            concepts.append((concept, proposed.importance))

        lesson = repositories.create_lesson(
            db,
            Lesson(
                lesson_id=lesson_id,
                learning_path_id=None,
                student_id=student_id,
                topic=request.topic,
                level=request.level,
                title=content.title,
                objective=content.objective,
                original_input=serialize_json(request.model_dump(mode="json")),
                notes=request.notes,
                lesson_json=serialize_json(content.model_dump(mode="json")),
                status="GENERATED",
                created_at=now,
                updated_at=now,
            ),
        )

        for concept, importance in concepts:
            repositories.create_lesson_concept(
                db,
                LessonConcept(
                    lesson_id=lesson_id,
                    concept_id=concept.concept_id,
                    importance=importance,
                ),
            )

        repositories.create_history_event(
            db,
            LearningHistory(
                history_id=generate_history_id(),
                student_id=student_id,
                event_type="LESSON_CREATED",
                entity_type="LESSON",
                entity_id=lesson_id,
                metadata_json=serialize_json({"topic": request.topic, "level": request.level}),
                created_at=now,
            ),
        )

        if target_directory.exists():
            raise FileExistsError("Generated lesson path already exists")
        # This rename is atomic on the same filesystem, but it cannot join the
        # SQLite transaction. Failure handling below compensates where possible.
        os.replace(stage_directory, target_directory)
        state["published"] = True
    return lesson


def _is_concept_insert_race(error: Exception, normalized_name: str | None) -> bool:
    if normalized_name is None:
        return False
    message = str(getattr(error, "orig", error)).lower()
    if isinstance(error, IntegrityError):
        return "unique constraint failed: concepts.name" in message
    if isinstance(error, OperationalError):
        return "database is locked" in message or "database table is locked" in message
    return False


def _committed_lesson_after_error(lesson_id: str) -> Lesson | bool | None:
    """Return the committed row, False if absent, or None if commit state is unknown."""
    from backend.database.database import get_db_session

    probe = None
    try:
        probe = get_db_session()
        return probe.get(Lesson, lesson_id) or False
    except SQLAlchemyError:
        return None
    finally:
        if probe is not None:
            probe.close()


def create_lesson(
    db: Session,
    student_id: str,
    topic: str,
    level: int,
    student_input: str | None,
    notes: str | None,
) -> Lesson:
    """Generate, validate, persist, and publish a lesson as one compensated operation."""
    try:
        request = LessonGenerationRequest(
            topic=topic,
            level=level,
            student_input=student_input,
            notes=notes,
        )
    except ValidationError:
        raise LessonOutputValidationError from None

    generated = generate_lesson_content(
        student_id,
        request.topic,
        request.level,
        request.student_input,
        request.notes,
    )
    content = _validated_content(generated, request)
    input_json = request.model_dump(mode="json")
    lesson_json = content.model_dump(mode="json")
    # Serialization checks that the approved opaque lesson arrays remain JSON-compatible.
    serialize_json(lesson_json)
    serialize_json(input_json)

    lesson_id = generate_lesson_id()
    target_directory = get_lesson_directory(student_id, lesson_id)
    lesson_root = target_directory.parent
    stage_directory: Path | None = None
    publication_state = {"published": False, "creating_concept_name": None}

    try:
        lesson_root.mkdir(parents=True, exist_ok=True)
        if target_directory.exists():
            raise FileExistsError("Generated lesson path already exists")
        stage_directory = Path(tempfile.mkdtemp(prefix=f".{lesson_id}.", dir=lesson_root))
        write_json(stage_directory / "input.json", input_json)
        write_json(stage_directory / "lesson.json", lesson_json)

        now = datetime.now(timezone.utc)
        # The route supplies a fresh session; this service owns every DB write.
        lesson = None
        for attempt in range(3):
            publication_state = {"published": False, "creating_concept_name": None}
            try:
                lesson = _persist_lesson_transaction(
                    db, student_id, request, content, lesson_id, now,
                    stage_directory, target_directory, publication_state,
                )
                break
            except (IntegrityError, OperationalError) as exc:
                conflict_name = publication_state["creating_concept_name"]
                if not _is_concept_insert_race(exc, conflict_name) or attempt == 2:
                    raise
                db.rollback()
                existing = repositories.get_concept_by_name(db, conflict_name)
                db.rollback()
                if isinstance(exc, IntegrityError) and existing is None:
                    raise
                # A competing SQLite writer may still be finishing its commit.
                time.sleep(0.05 * (attempt + 1))
        if lesson is None:
            raise LessonPersistenceError
        stage_directory = None
        return lesson
    except Exception as exc:
        committed_lesson = None
        target_is_safe_to_remove = not publication_state["published"]
        if publication_state["published"]:
            committed_lesson = _committed_lesson_after_error(lesson_id)
            if isinstance(committed_lesson, Lesson):
                # The commit completed despite a post-commit error. Keep its files
                # and report the already-persisted lesson as successful.
                return committed_lesson
            target_is_safe_to_remove = committed_lesson is False

        cleanup_errors = []
        cleanup_paths = [stage_directory]
        if target_is_safe_to_remove and publication_state["published"]:
            cleanup_paths.append(target_directory)
        for cleanup_path in cleanup_paths:
            try:
                _cleanup(cleanup_path)
            except OSError as cleanup_error:
                cleanup_errors.append(cleanup_error)
        if cleanup_errors:
            raise LessonPersistenceError(
                "Lesson persistence failed and artifact cleanup was incomplete",
                cleanup_errors=tuple(cleanup_errors),
            ) from exc
        if isinstance(exc, (OSError, SQLAlchemyError)):
            raise LessonPersistenceError from None
        raise
