"""Validated response models for the student knowledge API."""
from __future__ import annotations

from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, model_validator


class KnowledgeItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    concept_id: str
    concept_name: str
    mastery_score: float = Field(ge=0, le=1)
    confidence_score: float = Field(ge=0, le=1)
    status: Literal["UNKNOWN", "WEAK", "DEVELOPING", "STRONG", "MASTERED"]
    attempt_count: int
    correct_count: int


class LessonNode(BaseModel):
    model_config = ConfigDict(extra="forbid")

    node_id: str
    node_type: Literal["LESSON"]
    label: str
    owner: Literal["GLOBAL", "STUDENT"]
    level: Literal[1, 2, 3] | None


class ConceptNode(BaseModel):
    model_config = ConfigDict(extra="forbid")

    node_id: str
    node_type: Literal["CONCEPT"]
    label: str
    description: str
    difficulty: Literal["FOUNDATIONAL", "INTERMEDIATE", "ADVANCED"]
    has_evidence: bool
    mastery_score: float | None = Field(ge=0, le=1)
    confidence_score: float | None = Field(ge=0, le=1)
    status: Literal["NO_EVIDENCE", "UNKNOWN", "WEAK", "DEVELOPING", "STRONG", "MASTERED"]
    attempt_count: int
    correct_count: int

    @model_validator(mode="after")
    def evidence_matches_state(self):
        if self.has_evidence:
            if self.status == "NO_EVIDENCE" or self.mastery_score is None or self.confidence_score is None:
                raise ValueError("Evidence-bearing graph nodes require persisted mastery values.")
        elif self.status != "NO_EVIDENCE" or self.mastery_score is not None or self.confidence_score is not None or self.attempt_count or self.correct_count:
            raise ValueError("Nodes without evidence must not claim persisted mastery values.")
        return self


GraphNode = Annotated[Union[LessonNode, ConceptNode], Field(discriminator="node_type")]


class KnowledgeEdge(BaseModel):
    model_config = ConfigDict(extra="forbid")

    edge_id: str
    source: str
    target: str
    relationship_type: Literal["TEACHES", "PREREQUISITE_OF", "REQUIRES", "PART_OF", "RELATED_TO"]
    strength: float = Field(ge=0, le=1)


class KnowledgeGraph(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nodes: list[GraphNode]
    edges: list[KnowledgeEdge]

    @model_validator(mode="after")
    def references_resolve(self):
        node_ids = [node.node_id for node in self.nodes]
        edge_ids = [edge.edge_id for edge in self.edges]
        if len(node_ids) != len(set(node_ids)):
            raise ValueError("Knowledge graph node identifiers must be unique.")
        if len(edge_ids) != len(set(edge_ids)):
            raise ValueError("Knowledge graph edge identifiers must be unique.")
        known = set(node_ids)
        if any(edge.source not in known or edge.target not in known for edge in self.edges):
            raise ValueError("Knowledge graph edges must reference included nodes.")
        return self
