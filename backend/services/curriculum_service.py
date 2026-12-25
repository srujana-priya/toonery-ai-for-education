"""Services for the shared Data Structures curriculum and its read APIs."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy.orm import Session

from backend.schemas.lesson import GeminiLessonContent
from backend.database import repositories
from backend.database.models import Course, LearningPath, LearningPathItem, Lesson
from backend.utils.json_utils import validate_json_compatible
from backend.utils.ids import (
    generate_course_id,
    generate_learning_path_id,
    generate_learning_path_item_id,
    generate_lesson_id,
)


DEFAULT_COURSE_TITLE = "Data Structures"
DEFAULT_PATH_TITLE = "Data Structures Learning Path"
DEFAULT_PATH_DESCRIPTION = "The ordered global curriculum for Data Structures."
DEFAULT_COURSE_DESCRIPTION = "A structured curriculum covering data structures and core algorithms."
DEFAULT_COURSE_DIFFICULTY = "Foundational to advanced"
GLOBAL_LESSON_CONTENT_PATH = Path(__file__).resolve().parents[2] / "data" / "global_lesson_content.json"

CURRICULUM_TOPICS = (
    "Introduction to Data Structures",
    "Arrays",
    "Linked Lists",
    "Singly Linked List",
    "Doubly Linked List",
    "Circular Linked List",
    "Stack",
    "Stack Operations: Push, Pop, Peek",
    "Stack Implementation Using Arrays",
    "Stack Implementation Using Linked Lists",
    "Stack Applications",
    "Queue",
    "Queue Operations: Enqueue and Dequeue",
    "Queue Implementation Using Arrays",
    "Queue Implementation Using Linked Lists",
    "Circular Queue",
    "Priority Queue",
    "Queue Applications",
    "Trees",
    "Tree Terminology and Basics",
    "Binary Trees",
    "Binary Tree Representation",
    "Binary Tree Traversal Concepts",
    "Binary Search Tree",
    "BST Search",
    "BST Insertion",
    "BST Deletion",
    "BST Complexity",
    "Binary Tree vs Binary Search Tree",
    "Tree Traversals",
    "BFS / Level Order Traversal",
    "DFS Traversal",
    "Inorder Traversal",
    "Preorder Traversal",
    "Postorder Traversal",
    "Recursive vs Iterative Traversal",
    "AVL Trees",
    "Balance Factor",
    "LL Rotation",
    "RR Rotation",
    "LR Rotation",
    "RL Rotation",
    "AVL Insertion",
    "AVL Complexity",
    "Heaps",
    "Min Heap",
    "Max Heap",
    "Heapify",
    "Heap-Based Priority Queue",
    "Heap Complexity",
    "Graphs",
    "Directed and Undirected Graphs",
    "Weighted and Unweighted Graphs",
    "Graph Representation",
    "Adjacency Matrix",
    "Adjacency List",
    "Graph BFS",
    "Graph DFS",
    "Hashing",
    "Hash Functions and Hash Tables",
    "Collision Handling",
    "Separate Chaining",
    "Open Addressing",
    "Hashing Complexity",
)


class CurriculumAuthenticationRequired(Exception):
    """Raised when a private learning path is requested without a session."""


class CurriculumAccessDenied(Exception):
    """Raised when a private learning path belongs to another student."""


class GlobalLessonContentError(ValueError):
    """A curated global lesson entry cannot be resolved or validated."""

    def __init__(self, code: str, message: str, *, missing_content: bool = False):
        super().__init__(message)
        self.code = code
        self.missing_content = missing_content


def _unique_json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise GlobalLessonContentError(
                "VIDEO_INPUT_UNAVAILABLE", "Curated lesson content contains a duplicate JSON key."
            )
        result[key] = value
    return result


def _read_global_lesson_content_source() -> dict:
    try:
        with GLOBAL_LESSON_CONTENT_PATH.open("r", encoding="utf-8") as source_file:
            source = json.load(source_file, object_pairs_hook=_unique_json_object)
    except GlobalLessonContentError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise GlobalLessonContentError(
            "VIDEO_INPUT_UNAVAILABLE", "Curated global lesson content is unavailable or malformed."
        ) from None

    if not isinstance(source, dict) or set(source) != {"entries"} or not isinstance(source["entries"], list):
        raise GlobalLessonContentError(
            "VIDEO_INPUT_UNAVAILABLE", "Curated global lesson content has an invalid source structure."
        )
    return source


def resolve_global_lesson_content(
    db: Session,
    lesson_id: str,
    level: int,
) -> tuple[dict, str]:
    """Resolve validated curated content and its version for one global lesson/level."""
    from backend.utils.validators import validate_identifier, validate_level

    try:
        validate_identifier(lesson_id, "LES")
        validate_level(level)
    except (TypeError, ValueError):
        raise GlobalLessonContentError("INVALID_INPUT", "A valid lesson ID and level 1, 2, or 3 are required.") from None

    lesson = repositories.get_lesson(db, lesson_id)
    if lesson is None or lesson.student_id is not None:
        raise GlobalLessonContentError(
            "VIDEO_INPUT_UNAVAILABLE", "The requested global curriculum lesson is unavailable."
        )

    source = _read_global_lesson_content_source()
    matches = []
    seen_keys = set()
    required_entry_fields = {"lesson_id", "level", "content_version", "lesson_content"}
    for entry in source["entries"]:
        if not isinstance(entry, dict) or set(entry) != required_entry_fields:
            raise GlobalLessonContentError(
                "VIDEO_INPUT_UNAVAILABLE", "A curated lesson entry has an invalid structure."
            )
        entry_lesson_id = entry["lesson_id"]
        entry_level = entry["level"]
        if not isinstance(entry_lesson_id, str) or isinstance(entry_level, bool) or not isinstance(entry_level, int):
            raise GlobalLessonContentError(
                "VIDEO_INPUT_UNAVAILABLE", "A curated lesson entry has an invalid lesson ID or level."
            )
        try:
            validate_identifier(entry_lesson_id, "LES")
            validate_level(entry_level)
        except (TypeError, ValueError):
            raise GlobalLessonContentError(
                "VIDEO_INPUT_UNAVAILABLE", "A curated lesson entry has an invalid lesson ID or level."
            ) from None
        key = (entry_lesson_id, entry_level)
        if key in seen_keys:
            raise GlobalLessonContentError(
                "VIDEO_INPUT_UNAVAILABLE", "Curated lesson content contains a duplicate lesson and level entry."
            )
        seen_keys.add(key)
        if key == (lesson_id, level):
            matches.append(entry)
        if not isinstance(entry["content_version"], str) or not entry["content_version"].strip():
            raise GlobalLessonContentError(
                "VIDEO_INPUT_UNAVAILABLE", "A curated lesson content version is invalid."
            )

    if not matches:
        raise GlobalLessonContentError(
            "VIDEO_INPUT_UNAVAILABLE", "No curated content exists for the requested lesson and level.",
            missing_content=True,
        )

    entry = matches[0]
    version = entry["content_version"]
    if not isinstance(version, str) or not version.strip():
        raise GlobalLessonContentError(
            "VIDEO_INPUT_UNAVAILABLE", "The curated lesson content version is invalid."
        )
    try:
        content = GeminiLessonContent.model_validate(entry["lesson_content"])
    except (ValidationError, TypeError, ValueError):
        raise GlobalLessonContentError(
            "VIDEO_INPUT_UNAVAILABLE", "Curated lesson content does not match the lesson contract."
        ) from None

    if content.topic != lesson.topic or content.title != lesson.title or content.level != level:
        raise GlobalLessonContentError(
            "VIDEO_INPUT_UNAVAILABLE", "Curated lesson topic, title, or level does not match its curriculum entry."
        )
    validated_content = content.model_dump(mode="json")
    try:
        validate_json_compatible(validated_content)
    except ValueError:
        raise GlobalLessonContentError(
            "VIDEO_INPUT_UNAVAILABLE", "Curated lesson content is not valid JSON data."
        ) from None
    return validated_content, version.strip()


def initialize_default_curriculum(db: Session) -> None:
    """Create the canonical global curriculum without owning the transaction."""
    now = datetime.now(timezone.utc)
    course = repositories.get_default_course(db)
    if course is None:
        course = repositories.create_course(db, Course(
            course_id=generate_course_id(),
            title=DEFAULT_COURSE_TITLE,
            description=DEFAULT_COURSE_DESCRIPTION,
            difficulty=DEFAULT_COURSE_DIFFICULTY,
            created_by=None,
            is_active=True,
            created_at=now,
            updated_at=now,
        ))
    path = repositories.get_predefined_learning_path(db, course.course_id, DEFAULT_PATH_TITLE)
    if path is None:
        path = repositories.create_learning_path(db, LearningPath(
            learning_path_id=generate_learning_path_id(),
            course_id=course.course_id,
            student_id=None,
            title=DEFAULT_PATH_TITLE,
            description=DEFAULT_PATH_DESCRIPTION,
            path_type="PREDEFINED",
            created_at=now,
            updated_at=now,
        ))

    for sequence_number, topic in enumerate(CURRICULUM_TOPICS, start=1):
        lesson = repositories.get_curriculum_lesson(db, path.learning_path_id, topic)
        if lesson is None:
            lesson = repositories.create_lesson(db, Lesson(
                lesson_id=generate_lesson_id(),
                learning_path_id=path.learning_path_id,
                student_id=None,
                topic=topic,
                level=None,
                title=topic,
                objective=None,
                original_input=None,
                notes=None,
                lesson_json=None,
                status=None,
                created_at=now,
                updated_at=now,
            ))

        item = repositories.get_learning_path_item_by_sequence(
            db, path.learning_path_id, sequence_number
        )
        if item is None:
            repositories.create_learning_path_item(db, LearningPathItem(
                learning_path_item_id=generate_learning_path_item_id(),
                learning_path_id=path.learning_path_id,
                lesson_id=lesson.lesson_id,
                sequence_number=sequence_number,
                is_required=True,
                created_at=now,
            ))
        elif item.lesson_id != lesson.lesson_id:
            raise ValueError(
                "Default curriculum sequence conflicts with an existing learning-path item: "
                f"{sequence_number}"
            )


def list_courses(db: Session) -> list[Course]:
    return repositories.get_courses(db)


def get_active_course(db: Session, course_id: str) -> Course | None:
    course = repositories.get_course(db, course_id)
    return course if course is not None and course.is_active else None


def get_course_learning_paths(
    db: Session, course_id: str, student_id: str | None
) -> list[LearningPath]:
    paths = repositories.get_learning_paths_for_student(db, student_id or "")
    return [
        path for path in paths
        if path.course_id == course_id
        and (path.path_type == "PREDEFINED" or path.student_id == student_id)
    ]


def list_learning_paths_for_student(db: Session, student_id: str) -> list[LearningPath]:
    paths = repositories.get_learning_paths_for_student(db, student_id)
    applicable: list[LearningPath] = []
    for path in paths:
        if path.student_id == student_id:
            applicable.append(path)
        elif path.student_id is None and path.path_type == "PREDEFINED":
            course = repositories.get_course(db, path.course_id)
            if course is not None and course.is_active:
                applicable.append(path)
    return applicable


def get_learning_path_contents(
    db: Session, learning_path_id: str, student_id: str | None
) -> tuple[LearningPath, list[tuple[LearningPathItem, Lesson]]] | None:
    path = repositories.get_learning_path(db, learning_path_id)
    if path is None:
        return None
    if path.student_id is None and path.path_type == "PREDEFINED":
        course = repositories.get_course(db, path.course_id)
        if course is None or not course.is_active:
            return None
    elif path.student_id is None:
        raise CurriculumAccessDenied
    elif student_id is None:
        raise CurriculumAuthenticationRequired
    elif path.student_id != student_id:
        raise CurriculumAccessDenied

    contents: list[tuple[LearningPathItem, Lesson]] = []
    for item in repositories.get_learning_path_items(db, path.learning_path_id):
        lesson = repositories.get_lesson(db, item.lesson_id)
        if lesson is not None:
            if lesson.student_id is not None and lesson.student_id != student_id:
                if student_id is None:
                    raise CurriculumAuthenticationRequired
                raise CurriculumAccessDenied
            contents.append((item, lesson))
    return path, contents


def get_accessible_lesson(db: Session, lesson_id: str, student_id: str) -> Lesson | None:
    lesson = repositories.get_lesson(db, lesson_id)
    if lesson is None:
        return None
    if lesson.student_id is not None and lesson.student_id != student_id:
        raise CurriculumAccessDenied
    return lesson


def curriculum_progress_identity(db: Session, lesson: Lesson, student_id: str) -> Lesson | None:
    """Return the curriculum item a valid accessible lesson represents.

    Ad-hoc student lessons retain their own identity. A derivative projects to
    its source only when ownership, level, stored content, and canonical
    concept mappings still validate; corrupt derivatives never grant credit.
    """
    if lesson.source_curriculum_lesson_id is None:
        if lesson.student_id is None or lesson.student_id == student_id:
            return lesson
        return None
    if (lesson.student_id != student_id or lesson.learning_path_id is not None
            or lesson.level not in (1, 2, 3) or lesson.status != "GENERATED"
            or not lesson.lesson_json):
        return None
    source = repositories.get_lesson(db, lesson.source_curriculum_lesson_id)
    if (source is None or source.student_id is not None or source.source_curriculum_lesson_id is not None
            or source.level is not None or source.lesson_json is not None or not source.learning_path_id):
        return None
    path = repositories.get_learning_path(db, source.learning_path_id)
    if path is None or path.student_id is not None or path.path_type != "PREDEFINED":
        return None
    if not any(item.lesson_id == source.lesson_id for item in repositories.get_learning_path_items(db, path.learning_path_id)):
        return None
    try:
        content = GeminiLessonContent.model_validate(json.loads(lesson.lesson_json), strict=True)
    except (ValidationError, TypeError, ValueError, json.JSONDecodeError):
        return None
    if (content.topic != source.topic or content.level != lesson.level
            or content.title != lesson.title or content.objective != lesson.objective):
        return None
    mappings = repositories.get_lesson_concepts(db, lesson.lesson_id)
    concepts = {item.concept_id: item for item in repositories.get_concepts_by_ids(
        db, sorted({mapping.concept_id for mapping in mappings})
    )}
    normalize = lambda value: " ".join(value.strip().lower().split())
    actual = sorted(
        (normalize(concepts[mapping.concept_id].name), float(mapping.importance))
        for mapping in mappings if mapping.concept_id in concepts
    )
    expected = sorted((normalize(item.name), float(item.importance)) for item in content.concepts)
    if len(actual) != len(mappings) or actual != expected:
        return None
    return source


def list_student_lessons(db: Session, student_id: str) -> list[Lesson]:
    return repositories.get_student_lessons(db, student_id)


def timestamp(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def course_data(course: Course) -> dict:
    return {
        "course_id": course.course_id,
        "title": course.title,
        "description": course.description,
        "difficulty": course.difficulty,
        "created_by": course.created_by,
        "is_active": course.is_active,
        "created_at": timestamp(course.created_at),
        "updated_at": timestamp(course.updated_at),
    }


def learning_path_data(path: LearningPath) -> dict:
    return {
        "learning_path_id": path.learning_path_id,
        "course_id": path.course_id,
        "student_id": path.student_id,
        "title": path.title,
        "description": path.description,
        "path_type": path.path_type,
        "created_at": timestamp(path.created_at),
        "updated_at": timestamp(path.updated_at),
    }


def lesson_data(lesson: Lesson) -> dict:
    return {
        "lesson_id": lesson.lesson_id,
        "learning_path_id": lesson.learning_path_id,
        "student_id": lesson.student_id,
        "source_curriculum_lesson_id": lesson.source_curriculum_lesson_id,
        "topic": lesson.topic,
        "level": lesson.level,
        "title": lesson.title,
        "objective": lesson.objective,
        "original_input": lesson.original_input,
        "notes": lesson.notes,
        "lesson_json": json.loads(lesson.lesson_json) if lesson.lesson_json is not None else None,
        "status": lesson.status,
        "created_at": timestamp(lesson.created_at),
        "updated_at": timestamp(lesson.updated_at),
    }
