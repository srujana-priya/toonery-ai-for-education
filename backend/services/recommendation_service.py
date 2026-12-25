"""Persistence, retrieval, and ownership for deterministic recommendations."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.database import repositories
from backend.database.models import LearningHistory, Recommendation
from backend.knowledge.recommendation_engine import generate_recommendations
from backend.utils.ids import generate_history_id, generate_recommendation_id
from backend.utils.json_utils import serialize_json
from backend.utils.validators import validate_identifier


class RecommendationError(Exception):
    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code


def _invalid_student(student_id: str) -> None:
    try:
        validate_identifier(student_id, "STU")
    except (TypeError, ValueError):
        raise RecommendationError(400, "INVALID_INPUT", "A valid student ID is required.") from None


def _start_write(db: Session) -> None:
    if db.in_transaction():
        db.rollback()
    if db.get_bind().dialect.name != "sqlite":
        raise RecommendationError(500, "DATABASE_ERROR", "Recommendation persistence requires SQLite.")
    db.connection().exec_driver_sql("BEGIN IMMEDIATE")


def _serialize_recommendation(row: Recommendation, lesson, concept, student_id: str) -> dict | None:
    if row.lesson_id and (lesson is None or (lesson.student_id is not None and lesson.student_id != student_id)):
        return None
    if row.concept_id and concept is None:
        return None
    return {
        "recommendation_id": row.recommendation_id,
        "student_id": row.student_id,
        "concept_id": row.concept_id,
        "concept_name": concept.name if concept else None,
        "lesson_id": row.lesson_id,
        "lesson_title": lesson.title if lesson else None,
        "recommendation_type": row.recommendation_type,
        "reason": row.reason,
        "priority": row.priority,
        "status": row.status,
        "created_at": _iso(row.created_at),
        "completed_at": _iso(row.completed_at),
    }


def _iso(value):
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def get_student_recommendations(db: Session, student_id: str) -> dict:
    """Reconcile current justified candidates, then return pending own records.

    The existing GET contract has no generation route. Reconciliation is
    therefore an idempotent service side effect of this read/dashboard request.
    """
    _invalid_student(student_id)
    try:
        _start_write(db)
        now = datetime.now(timezone.utc)
        pending_rows = repositories.get_student_recommendations(db, student_id)
        pending_keys = {
            (row.recommendation_type, row.concept_id, row.lesson_id)
            for row in pending_rows
        }
        for candidate in generate_recommendations(db, student_id):
            key = (candidate["recommendation_type"], candidate["concept_id"], candidate["lesson_id"])
            if key in pending_keys:
                continue
            recommendation = Recommendation(
                recommendation_id=generate_recommendation_id(),
                student_id=student_id,
                concept_id=candidate["concept_id"],
                lesson_id=candidate["lesson_id"],
                recommendation_type=candidate["recommendation_type"],
                reason=candidate["reason"],
                priority=candidate["priority"],
                status="PENDING",
                created_at=now,
                completed_at=None,
            )
            repositories.create_recommendation(db, recommendation)
            pending_keys.add(key)
            repositories.create_history_event(db, LearningHistory(
                history_id=generate_history_id(),
                student_id=student_id,
                event_type="RECOMMENDATION_CREATED",
                entity_type="RECOMMENDATION",
                entity_id=recommendation.recommendation_id,
                metadata_json=serialize_json({
                    "recommendation_id": recommendation.recommendation_id,
                    "recommendation_type": recommendation.recommendation_type,
                    "concept_id": recommendation.concept_id,
                    "lesson_id": recommendation.lesson_id,
                    "reason": recommendation.reason,
                    "priority": recommendation.priority,
                }),
                created_at=now,
            ))
        db.commit()
        rows = repositories.get_recommendation_records(db, student_id, pending_only=True)
        return {"recommendations": [item for row, lesson, concept in rows
                                     if (item := _serialize_recommendation(row, lesson, concept, student_id)) is not None]}
    except RecommendationError:
        db.rollback()
        raise
    except SQLAlchemyError:
        db.rollback()
        raise RecommendationError(500, "DATABASE_ERROR", "Recommendations could not be loaded.") from None


def complete_recommendation(db: Session, student_id: str, recommendation_id: str) -> dict:
    _invalid_student(student_id)
    try:
        validate_identifier(recommendation_id, "REC")
    except (TypeError, ValueError):
        raise RecommendationError(400, "INVALID_INPUT", "A valid recommendation ID is required.") from None
    try:
        _start_write(db)
        row = repositories.get_recommendation(db, recommendation_id)
        if row is None:
            raise RecommendationError(404, "RECOMMENDATION_NOT_FOUND", "The requested recommendation was not found.")
        if row.student_id != student_id:
            raise RecommendationError(403, "FORBIDDEN", "The requested recommendation is not available.")
        if row.status == "PENDING":
            now = datetime.now(timezone.utc)
            row.status = "COMPLETED"
            row.completed_at = now
            repositories.update_recommendation(db, row)
            repositories.create_history_event(db, LearningHistory(
                history_id=generate_history_id(),
                student_id=student_id,
                event_type="RECOMMENDATION_COMPLETED",
                entity_type="RECOMMENDATION",
                entity_id=row.recommendation_id,
                metadata_json=serialize_json({
                    "recommendation_id": row.recommendation_id,
                    "recommendation_type": row.recommendation_type,
                    "concept_id": row.concept_id,
                    "lesson_id": row.lesson_id,
                }),
                created_at=now,
            ))
        db.commit()
        return {"recommendation_id": row.recommendation_id, "status": row.status}
    except RecommendationError:
        db.rollback()
        raise
    except SQLAlchemyError:
        db.rollback()
        raise RecommendationError(500, "DATABASE_ERROR", "The recommendation could not be completed.") from None
