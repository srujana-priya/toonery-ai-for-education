"""Persistence and retrieval for student knowledge and graph data."""
from __future__ import annotations

import math
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from backend.database import repositories
from backend.database.models import Knowledge, LearningHistory
from backend.knowledge.mastery_engine import calculate_mastery, get_mastery_status
from backend.utils.ids import generate_knowledge_id
from backend.utils.ids import generate_history_id
from backend.utils.json_utils import serialize_json


def update_knowledge_from_evidence(
    db: Session,
    student_id: str,
    concept_id: str,
    evidence_score: float,
    observation_count: int,
    correct_count: int,
    source: str,
) -> Knowledge:
    """Apply one validated evidence aggregate inside the caller's transaction."""
    if source != "ASSESSMENT":
        raise ValueError("Only evaluated assessment evidence is accepted.")
    if (isinstance(observation_count, bool) or not isinstance(observation_count, int)
            or observation_count <= 0):
        raise ValueError("observation_count must be a positive integer.")
    if (isinstance(correct_count, bool) or not isinstance(correct_count, int)
            or not 0 <= correct_count <= observation_count):
        raise ValueError("correct_count must be an integer within observation_count.")
    if isinstance(evidence_score, bool) or not isinstance(evidence_score, (int, float)) or not math.isfinite(evidence_score) or not 0 <= evidence_score <= 1:
        raise ValueError("evidence_score must be between 0 and 1.")

    now = datetime.now(timezone.utc)
    item = repositories.get_student_knowledge_item(db, student_id, concept_id)
    old_mastery = item.mastery_score if item is not None else 0.0
    prior_observations = item.attempt_count if item is not None else 0
    new_mastery = calculate_mastery(old_mastery, float(evidence_score))
    total_observations = prior_observations + observation_count
    if item is None:
        item = Knowledge(
            knowledge_id=generate_knowledge_id(),
            student_id=student_id,
            concept_id=concept_id,
            mastery_score=new_mastery,
            confidence_score=min(1.0, total_observations / 5.0),
            status=get_mastery_status(new_mastery),
            attempt_count=total_observations,
            correct_count=correct_count,
            last_assessed_at=now,
            updated_at=now,
        )
        saved = repositories.create_knowledge(db, item)
    else:
        item.mastery_score = new_mastery
        item.confidence_score = min(1.0, total_observations / 5.0)
        item.status = get_mastery_status(new_mastery)
        item.attempt_count = total_observations
        item.correct_count += correct_count
        item.last_assessed_at = now
        item.updated_at = now
        saved = repositories.update_knowledge(db, item)
    repositories.create_history_event(db, LearningHistory(
        history_id=generate_history_id(),
        student_id=student_id,
        event_type="KNOWLEDGE_UPDATED",
        entity_type="CONCEPT",
        entity_id=concept_id,
        metadata_json=serialize_json({
            "concept_id": concept_id,
            "evidence_score": float(evidence_score),
            "observation_count": observation_count,
            "correct_count": correct_count,
            "mastery_score": saved.mastery_score,
            "confidence_score": saved.confidence_score,
            "status": saved.status,
            "source": source,
        }),
        created_at=now,
    ))
    return saved


def get_student_knowledge(db: Session, student_id: str) -> list:
    return repositories.get_student_knowledge(db, student_id)


def get_student_knowledge_graph(db: Session, student_id: str) -> dict:
    """Build a read-only graph from global and current-student lesson links."""
    lessons = repositories.get_accessible_lessons_for_student(db, student_id)
    lesson_ids = [lesson.lesson_id for lesson in lessons]
    mappings = repositories.get_lesson_concepts_for_lessons(db, lesson_ids)
    concept_ids = sorted({mapping.concept_id for mapping in mappings})
    concepts = repositories.get_concepts_by_ids(db, concept_ids)
    concept_by_id = {concept.concept_id: concept for concept in concepts}
    knowledge_by_concept = {
        item.concept_id: item for item in repositories.get_student_knowledge(db, student_id)
        if item.concept_id in concept_by_id
    }

    nodes = []
    lesson_by_id = {lesson.lesson_id: lesson for lesson in lessons}
    for lesson in lessons:
        nodes.append({
            "node_id": lesson.lesson_id,
            "node_type": "LESSON",
            "label": lesson.title,
            "owner": "GLOBAL" if lesson.student_id is None else "STUDENT",
            "level": lesson.level,
        })
    for concept in concepts:
        knowledge = knowledge_by_concept.get(concept.concept_id)
        nodes.append({
            "node_id": concept.concept_id,
            "node_type": "CONCEPT",
            "label": concept.name,
            "description": concept.description,
            "difficulty": concept.difficulty,
            "has_evidence": knowledge is not None,
            "mastery_score": knowledge.mastery_score if knowledge else None,
            "confidence_score": knowledge.confidence_score if knowledge else None,
            "status": knowledge.status if knowledge else "NO_EVIDENCE",
            "attempt_count": knowledge.attempt_count if knowledge else 0,
            "correct_count": knowledge.correct_count if knowledge else 0,
        })

    edges = []
    for mapping in mappings:
        if mapping.lesson_id not in lesson_by_id or mapping.concept_id not in concept_by_id:
            continue
        edges.append({
            "edge_id": f"lesson-concept:{mapping.lesson_id}:{mapping.concept_id}",
            "source": mapping.lesson_id,
            "target": mapping.concept_id,
            "relationship_type": "TEACHES",
            "strength": mapping.importance,
        })
    for relation in repositories.get_concept_relationships_for_concepts(db, concept_ids):
        if relation.from_concept_id in concept_by_id and relation.to_concept_id in concept_by_id:
            edges.append({
                "edge_id": relation.relationship_id,
                "source": relation.from_concept_id,
                "target": relation.to_concept_id,
                "relationship_type": relation.relationship_type,
                "strength": relation.strength,
            })
    return {
        "nodes": sorted(nodes, key=lambda item: (item["node_type"], item["node_id"])),
        "edges": sorted(edges, key=lambda item: item["edge_id"]),
    }


def get_weak_concepts(db: Session, student_id: str) -> list:
    return [item for item in get_student_knowledge(db, student_id) if item.status in {"UNKNOWN", "WEAK"}]
