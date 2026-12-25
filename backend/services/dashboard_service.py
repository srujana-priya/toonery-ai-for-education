"""Student dashboard projection composed from existing WH data services."""
from __future__ import annotations

from datetime import timezone

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.database import repositories
from backend.services.history_service import get_student_history
from backend.services.progress_service import get_student_progress
from backend.services.curriculum_service import curriculum_progress_identity
from backend.services.recommendation_service import RecommendationError, get_student_recommendations
from backend.utils.validators import validate_identifier


class DashboardError(Exception):
    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code


def _iso(value):
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def get_student_dashboard(db: Session, student_id: str) -> dict:
    try:
        validate_identifier(student_id, "STU")
    except (TypeError, ValueError):
        raise DashboardError(400, "INVALID_INPUT", "A valid student ID is required.") from None

    try:
        # These existing services own their evidence rules. Recommendation
        # reconciliation is idempotent and is the only dashboard read side
        # effect; no progress, history, or mastery records are synthesized.
        recommendations = get_student_recommendations(db, student_id)["recommendations"]
        progress = get_student_progress(db, student_id)
        history = get_student_history(db, student_id, limit=5, offset=0)
        path_rows = repositories.get_dashboard_path_rows(db, student_id)
        assessment_rows = repositories.get_student_assessment_progress_rows(db, student_id)
        knowledge_rows = repositories.get_student_knowledge(db, student_id)

        paths = {}
        courses = {}
        for path, course, item, lesson in path_rows:
            path_data = paths.setdefault(path.learning_path_id, {
                "learning_path_id": path.learning_path_id,
                "title": path.title,
                "path_type": path.path_type,
                "course_id": course.course_id,
                "course_title": course.title,
                "total_required_lessons": 0,
                "completed_required_lessons": 0,
                "completion_percent": None,
                "next_lesson": None,
                "_items": [],
            })
            courses.setdefault(course.course_id, {
                "course_id": course.course_id,
                "title": course.title,
                "total_required_lessons": 0,
                "completed_required_lessons": 0,
                "completion_percent": None,
                "learning_path_count": 0,
            })
            if item is not None and lesson is not None:
                path_data["_items"].append((item.sequence_number, item.learning_path_item_id, item, lesson))

        completed_lesson_ids = set()
        for _assessment, attempt, lesson in assessment_rows:
            if attempt is None or attempt.status != "COMPLETED":
                continue
            identity = curriculum_progress_identity(db, lesson, student_id)
            if identity is not None:
                completed_lesson_ids.add(identity.lesson_id)
        for path_data in paths.values():
            path_data["_items"].sort(key=lambda entry: (entry[0], entry[1]))
            required = [(item, lesson) for _, _, item, lesson in path_data["_items"] if item.is_required]
            completed = sum(1 for item, lesson in required if lesson.lesson_id in completed_lesson_ids)
            path_data["total_required_lessons"] = len(required)
            path_data["completed_required_lessons"] = completed
            path_data["completion_percent"] = round(100.0 * completed / len(required), 1) if required else None
            next_pair = next(((item, lesson) for item, lesson in required
                              if lesson.lesson_id not in completed_lesson_ids), None)
            if next_pair:
                item, lesson = next_pair
                path_data["next_lesson"] = {
                    "lesson_id": lesson.lesson_id,
                    "title": lesson.title,
                    "sequence_number": item.sequence_number,
                }
            course_data = courses[path_data["course_id"]]
            course_data["learning_path_count"] += 1
            course_data["total_required_lessons"] += len(required)
            course_data["completed_required_lessons"] += completed

        for course_data in courses.values():
            total = course_data["total_required_lessons"]
            course_data["completion_percent"] = round(
                100.0 * course_data["completed_required_lessons"] / total, 1
            ) if total else None

        path_by_id = {path.learning_path_id: path for path, _course, _item, _lesson in path_rows}
        latest = max(
            ((attempt.started_at, assessment, attempt, lesson)
             for assessment, attempt, lesson in assessment_rows if attempt is not None),
            key=lambda row: row[0], default=None,
        )
        current_learning = None
        if latest is not None:
            _, _assessment, attempt, lesson = latest
            context_lesson = curriculum_progress_identity(db, lesson, student_id) or lesson
            path_id = context_lesson.learning_path_id
            path_data = paths.get(path_id) if path_id else None
            course_title = path_data["course_title"] if path_data else None
            current_lesson = lesson if attempt.status == "IN_PROGRESS" else None
            if current_lesson is None and path_data and path_data["next_lesson"]:
                next_id = path_data["next_lesson"]["lesson_id"]
                current_lesson = next((candidate for _p, _c, _i, candidate in path_rows
                                       if candidate is not None and candidate.lesson_id == next_id), None)
            current_learning = {
                "course_title": course_title,
                "learning_path_id": path_id,
                "learning_path_title": path_data["title"] if path_data else None,
                "lesson_id": current_lesson.lesson_id if current_lesson else lesson.lesson_id,
                "lesson_title": current_lesson.title if current_lesson else lesson.title,
                "state": "IN_PROGRESS" if attempt.status == "IN_PROGRESS" else (
                    "NEXT" if current_lesson is not None and current_lesson.lesson_id != lesson.lesson_id else "LAST_ACTIVITY"
                ),
            }

        knowledge_summary = {status: 0 for status in ("UNKNOWN", "WEAK", "DEVELOPING", "STRONG", "MASTERED")}
        for row in knowledge_rows:
            if row.status in knowledge_summary:
                knowledge_summary[row.status] += 1
        knowledge_summary["tracked_concepts"] = len(knowledge_rows)

        for path_data in paths.values():
            path_data.pop("_items", None)
        return {
            "student_id": student_id,
            "progress": progress,
            "courses": sorted(courses.values(), key=lambda item: (item["title"], item["course_id"])),
            "learning_paths": sorted(paths.values(), key=lambda item: (item["course_title"], item["title"], item["learning_path_id"])),
            "current_learning": current_learning,
            "recent_activity": history["events"],
            "knowledge_summary": knowledge_summary,
            "recommendations": recommendations,
        }
    except DashboardError:
        raise
    except RecommendationError as exc:
        raise DashboardError(exc.status_code, exc.code, str(exc)) from None
    except SQLAlchemyError:
        raise DashboardError(500, "DATABASE_ERROR", "Dashboard data could not be loaded.") from None
