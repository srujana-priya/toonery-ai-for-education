"""Strict request, Gemini-output, and response schemas for lesson generation."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class LessonGenerationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    topic: str
    level: Literal[1, 2, 3]
    student_input: str | None = None
    notes: str | None = None

    @field_validator("topic")
    @classmethod
    def non_empty_topic(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("topic must not be blank")
        return value


class CurriculumPersonalizationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    level: Literal[1, 2, 3]


ConceptDifficulty = Literal["FOUNDATIONAL", "INTERMEDIATE", "ADVANCED"]


class GeminiConcept(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    name: str
    description: str
    difficulty: ConceptDifficulty
    importance: float = Field(ge=0.0, le=1.0)

    @field_validator("name", "description")
    @classmethod
    def non_empty_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("concept name and description must not be blank")
        return value


class GeminiLessonContent(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    topic: str
    level: Literal[1, 2, 3]
    title: str
    objective: str
    prerequisites: list[str]
    explanation: str
    concepts: list[GeminiConcept]
    examples: list[Any]
    important_points: list[Any]
    visual_requirements: list[Any]
    assessment_points: list[Any]

    @field_validator("topic", "title", "objective", "explanation")
    @classmethod
    def required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("required lesson text must not be blank")
        return value

    @field_validator("prerequisites")
    @classmethod
    def valid_prerequisites(cls, value: list[str]) -> list[str]:
        if any(not item.strip() for item in value):
            raise ValueError("prerequisites must contain non-empty strings")
        return [item.strip() for item in value]


class LessonGenerationData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lesson_id: str
    student_id: str
    topic: str
    level: int
    title: str
    objective: str
    status: Literal["GENERATED"]


class LessonGenerationResponse(BaseModel):
    success: Literal[True] = True
    data: LessonGenerationData
    error: None = None
