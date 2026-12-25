"""Authenticated student knowledge and graph retrieval routes."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.api.dependencies import get_current_student_id, get_db, require_student_access
from backend.schemas.knowledge import KnowledgeGraph
from backend.services.knowledge_service import (
    get_student_knowledge,
    get_student_knowledge_graph,
    get_weak_concepts,
)

router = APIRouter(tags=["knowledge"])


def _knowledge_item(db: Session, item) -> dict:
    from backend.database.repositories import get_concept
    concept = get_concept(db, item.concept_id)
    if concept is None:
        return None
    return {
        "concept_id": item.concept_id,
        "concept_name": concept.name,
        "mastery_score": item.mastery_score,
        "confidence_score": item.confidence_score,
        "status": item.status,
        "attempt_count": item.attempt_count,
        "correct_count": item.correct_count,
    }


@router.get("/students/{requested_student_id}/knowledge")
def get_knowledge_route(
    requested_student_id: str,
    db: Session = Depends(get_db),
    student_id: str = Depends(get_current_student_id),
):
    require_student_access(student_id, requested_student_id)
    records = get_student_knowledge(db, student_id)
    data = [_knowledge_item(db, item) for item in records]
    return {"success": True, "data": {"knowledge": [item for item in data if item is not None]}, "error": None}


@router.get("/students/{requested_student_id}/knowledge/weak")
def get_weak_knowledge_route(
    requested_student_id: str,
    db: Session = Depends(get_db),
    student_id: str = Depends(get_current_student_id),
):
    require_student_access(student_id, requested_student_id)
    records = get_weak_concepts(db, student_id)
    data = [_knowledge_item(db, item) for item in records]
    return {"success": True, "data": {"knowledge": [item for item in data if item is not None]}, "error": None}


@router.get("/students/{requested_student_id}/knowledge/graph")
def get_knowledge_graph_route(
    requested_student_id: str,
    db: Session = Depends(get_db),
    student_id: str = Depends(get_current_student_id),
):
    require_student_access(student_id, requested_student_id)
    graph = KnowledgeGraph.model_validate(get_student_knowledge_graph(db, student_id)).model_dump(mode="json")
    return {"success": True, "data": graph, "error": None}
