"""Relational concept-prerequisite traversal helpers."""
from __future__ import annotations

from sqlalchemy.orm import Session

from backend.database import repositories


def get_prerequisites(db: Session, concept_id: str) -> list:
    """Return transitive prerequisites using the documented edge direction."""
    if repositories.get_concept(db, concept_id) is None:
        return []
    found: dict[str, object] = {}
    pending = [concept_id]
    visited = set()
    while pending:
        current = pending.pop(0)
        if current in visited:
            continue
        visited.add(current)
        for relation in repositories.get_concept_relationships(db, current):
            prerequisite_id = None
            if relation.relationship_type == "PREREQUISITE_OF" and relation.to_concept_id == current:
                prerequisite_id = relation.from_concept_id
            elif relation.relationship_type == "REQUIRES" and relation.from_concept_id == current:
                prerequisite_id = relation.to_concept_id
            if prerequisite_id and prerequisite_id not in visited:
                prerequisite = repositories.get_concept(db, prerequisite_id)
                if prerequisite is not None:
                    found[prerequisite_id] = prerequisite
                    pending.append(prerequisite_id)
    return [found[key] for key in sorted(found)]


def find_missing_prerequisites(db: Session, student_id: str, concept_id: str) -> list:
    """Return prerequisites whose persisted mastery is below 0.50 (no row = 0)."""
    missing = []
    for concept in get_prerequisites(db, concept_id):
        knowledge = repositories.get_student_knowledge_item(db, student_id, concept.concept_id)
        if knowledge is None or knowledge.mastery_score < 0.50:
            missing.append(concept)
    return missing
