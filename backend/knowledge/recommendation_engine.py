"""Deterministic recommendation candidates from persisted WH learning data.

This module proposes records only. The recommendation service owns persistence,
deduplication, transaction boundaries, and history events.
"""
from __future__ import annotations

from backend.database import repositories
from backend.knowledge.concept_graph import find_missing_prerequisites
from backend.services.curriculum_service import curriculum_progress_identity


def _timestamp_key(value):
    if value is None:
        return 0.0
    try:
        return value.timestamp()
    except (AttributeError, OSError, OverflowError):
        return 0.0


def generate_recommendations(db, student_id: str) -> list[dict]:
    """Return ordered, explainable candidates supported by persisted records.

    Global paths are considered a student's learning context only after that
    student has an assessment attempt in the path. Student-owned paths are
    explicit student context. There is no course-enrollment table in V1.
    """
    lessons = repositories.get_accessible_lessons_for_student(db, student_id)
    lesson_by_id = {lesson.lesson_id: lesson for lesson in lessons}
    if not lesson_by_id:
        return []

    path_rows = repositories.get_dashboard_path_rows(db, student_id)
    path_items: dict[str, list[tuple[object, object]]] = {}
    path_by_id = {}
    lesson_order: dict[str, tuple[int, int]] = {}
    for path, course, item, lesson in path_rows:
        path_by_id[path.learning_path_id] = path
        path_items.setdefault(path.learning_path_id, [])
        if item is not None and lesson is not None:
            path_items[path.learning_path_id].append((item, lesson))
            lesson_order.setdefault(lesson.lesson_id, (len(path_by_id), item.sequence_number))
    for lesson in lessons:
        if lesson.source_curriculum_lesson_id is None:
            continue
        source = curriculum_progress_identity(db, lesson, student_id)
        if source is not None and source.lesson_id in lesson_order:
            lesson_order[lesson.lesson_id] = lesson_order[source.lesson_id]

    mappings = repositories.get_lesson_concepts_for_lessons(db, list(lesson_by_id))
    concept_by_id = {
        concept.concept_id: concept
        for concept in repositories.get_concepts_by_ids(db, sorted({mapping.concept_id for mapping in mappings}))
    }
    concept_to_lessons: dict[str, list[tuple[float, int, str]]] = {}
    for mapping in mappings:
        lesson = lesson_by_id.get(mapping.lesson_id)
        if lesson is None or mapping.concept_id not in concept_by_id:
            continue
        order = lesson_order.get(lesson.lesson_id, (10**6, 10**6))[1]
        concept_to_lessons.setdefault(mapping.concept_id, []).append(
            (-float(mapping.importance), order, lesson.lesson_id)
        )
    for values in concept_to_lessons.values():
        values.sort(key=lambda value: (value[0], value[1], lesson_by_id[value[2]].title, value[2]))

    assessment_rows = repositories.get_student_assessment_progress_rows(db, student_id)
    knowledge_rows = repositories.get_student_knowledge(db, student_id)
    knowledge_by_concept = {row.concept_id: row for row in knowledge_rows}
    completed_lessons = set()
    attempted_path_ids = set()
    for _assessment, attempt, lesson in assessment_rows:
        if attempt is None:
            continue
        identity = curriculum_progress_identity(db, lesson, student_id)
        if identity is None:
            continue
        if attempt.status == "COMPLETED":
            completed_lessons.add(identity.lesson_id)
        if identity.learning_path_id in path_by_id:
            attempted_path_ids.add(identity.learning_path_id)
    active_path_ids = {
        path_id for path_id, path in path_by_id.items() if path.student_id == student_id
    } | attempted_path_ids

    candidates: dict[tuple[str, str | None, str | None], dict] = {}

    def add(kind: str, concept_id: str | None, lesson_id: str | None,
            reason: str, priority: int, recency: float = 0.0):
        if lesson_id is not None and lesson_id not in lesson_by_id:
            return
        if concept_id is not None and concept_id not in concept_by_id:
            return
        key = (kind, concept_id, lesson_id)
        record = {
            "concept_id": concept_id,
            "lesson_id": lesson_id,
            "recommendation_type": kind,
            "reason": reason,
            "priority": priority,
            "_recency": recency,
        }
        prior = candidates.get(key)
        if prior is None or (priority, -recency) < (prior["priority"], -prior["_recency"]):
            candidates[key] = record

    latest_attempt_by_lesson = {}
    for _assessment, attempt, lesson in assessment_rows:
        if attempt is None or attempt.status != "COMPLETED":
            continue
        current = latest_attempt_by_lesson.get(lesson.lesson_id)
        if current is None or _timestamp_key(attempt.started_at) > _timestamp_key(current.started_at):
            latest_attempt_by_lesson[lesson.lesson_id] = attempt

    # Assessment-derived weak concepts are the sole source for remedial/review
    # recommendations. Missing prerequisite rows are interpreted per the
    # canonical graph rule (no evidence is below the 0.50 threshold).
    for knowledge in sorted(knowledge_rows, key=lambda row: row.concept_id):
        if knowledge.status not in {"UNKNOWN", "WEAK"}:
            continue
        target_concept = concept_by_id.get(knowledge.concept_id)
        if target_concept is None:
            continue
        missing = find_missing_prerequisites(db, student_id, knowledge.concept_id)
        if missing:
            for prerequisite in missing:
                mapped = concept_to_lessons.get(prerequisite.concept_id, [])
                if not mapped:
                    continue
                lesson_id = mapped[0][2]
                prerequisite_knowledge = knowledge_by_concept.get(prerequisite.concept_id)
                if prerequisite_knowledge is None:
                    explanation = "no mastery record is available"
                    priority = 1
                else:
                    explanation = f"recorded mastery is {prerequisite_knowledge.mastery_score:.0%}, below 50%"
                    priority = 1 if prerequisite_knowledge.mastery_score < 0.25 else 2
                add(
                    "PREREQUISITE", prerequisite.concept_id, lesson_id,
                    f"Before returning to {target_concept.name}, review {prerequisite.name}: {explanation}.",
                    priority,
                    _timestamp_key(knowledge.last_assessed_at),
                )
            continue

        mapped = concept_to_lessons.get(knowledge.concept_id, [])
        if not mapped:
            continue
        # Choose the most relevant accessible lesson with the strongest
        # persisted concept mapping. REVIEW/REMEDIAL are explicit canonical
        # actions and may revisit a previously completed lesson.
        lesson_id = mapped[0][2]
        attempts = [latest_attempt_by_lesson[item[2]] for item in mapped if item[2] in latest_attempt_by_lesson]
        latest = max(attempts, key=lambda attempt: _timestamp_key(attempt.started_at), default=None)
        low_score = latest is not None and latest.percentage is not None and latest.percentage < 50
        if low_score:
            lesson_id = next((item[2] for item in mapped if item[2] in latest_attempt_by_lesson
                              and latest_attempt_by_lesson[item[2]] is latest), lesson_id)
            add(
                "REMEDIAL", knowledge.concept_id, lesson_id,
                f"Your latest completed assessment for {lesson_by_id[lesson_id].title} was {latest.percentage:.0f}%; review {target_concept.name}.",
                3, _timestamp_key(latest.started_at),
            )
        else:
            add(
                "REVIEW", knowledge.concept_id, lesson_id,
                f"Your recorded mastery for {target_concept.name} is {knowledge.mastery_score:.0%}; review {lesson_by_id[lesson_id].title}.",
                4, _timestamp_key(knowledge.last_assessed_at),
            )

    # Recommend a next required lesson only for an owned path or a shared path
    # where persisted assessment activity establishes the student's context.
    for path_id in sorted(active_path_ids):
        items = sorted(path_items.get(path_id, []), key=lambda pair: (pair[0].sequence_number, pair[0].learning_path_item_id))
        target = next((lesson for item, lesson in items
                       if item.is_required and lesson.lesson_id not in completed_lessons), None)
        if target is None:
            continue
        path = path_by_id[path_id]
        add(
            "NEXT_LESSON", None, target.lesson_id,
            f"Continue {path.title}: {target.title} is the earliest required lesson without a completed assessment attempt.",
            5,
            max((_timestamp_key(attempt.started_at) for assessment, attempt, lesson in assessment_rows
                 if attempt is not None
                 and (curriculum_progress_identity(db, lesson, student_id) or lesson).learning_path_id == path_id), default=0.0),
        )

    ordered = sorted(candidates.values(), key=lambda record: (
        record["priority"], -record["_recency"], record["recommendation_type"],
        record["lesson_id"] or "", record["concept_id"] or "",
    ))
    for record in ordered:
        record.pop("_recency", None)
    return ordered
