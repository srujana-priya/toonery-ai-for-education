"""Response schemas for the persisted-data dashboard and recommendations."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class DashboardProgress(BaseModel):
    model_config = ConfigDict(extra="forbid")
    student_id: str
    completed_lessons: int = Field(ge=0)
    available_lessons: int = Field(ge=0)
    completion_percent: float = Field(ge=0, le=100)
    completed_assessments: int = Field(ge=0)
    available_assessments: int = Field(ge=0)
    assessment_completion_percent: float = Field(ge=0, le=100)
    completed_attempts: int = Field(ge=0)
    in_progress_attempts: int = Field(ge=0)
    completed_videos: int = Field(ge=0)


class DashboardLessonPreview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lesson_id: str
    title: str
    sequence_number: int = Field(ge=1)


class DashboardLearningPath(BaseModel):
    model_config = ConfigDict(extra="forbid")
    learning_path_id: str
    title: str
    path_type: str
    course_id: str
    course_title: str
    total_required_lessons: int = Field(ge=0)
    completed_required_lessons: int = Field(ge=0)
    completion_percent: float | None = Field(default=None, ge=0, le=100)
    next_lesson: DashboardLessonPreview | None = None


class DashboardCourse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    course_id: str
    title: str
    total_required_lessons: int = Field(ge=0)
    completed_required_lessons: int = Field(ge=0)
    completion_percent: float | None = Field(default=None, ge=0, le=100)
    learning_path_count: int = Field(ge=0)


class DashboardActivity(BaseModel):
    model_config = ConfigDict(extra="forbid")
    history_id: str
    activity_type: str
    entity_type: str
    entity_id: str
    details: dict
    created_at: str


class DashboardKnowledgeSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")
    UNKNOWN: int = Field(ge=0)
    WEAK: int = Field(ge=0)
    DEVELOPING: int = Field(ge=0)
    STRONG: int = Field(ge=0)
    MASTERED: int = Field(ge=0)
    tracked_concepts: int = Field(ge=0)


class RecommendationItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recommendation_id: str
    student_id: str
    concept_id: str | None
    concept_name: str | None
    lesson_id: str | None
    lesson_title: str | None
    recommendation_type: Literal["PREREQUISITE", "REMEDIAL", "NEXT_LESSON", "REVIEW"]
    reason: str = Field(min_length=1)
    priority: int = Field(ge=1, le=5)
    status: Literal["PENDING", "COMPLETED"]
    created_at: str
    completed_at: str | None


class CurrentLearning(BaseModel):
    model_config = ConfigDict(extra="forbid")
    course_title: str | None
    learning_path_id: str | None
    learning_path_title: str | None
    lesson_id: str
    lesson_title: str
    state: Literal["IN_PROGRESS", "NEXT", "LAST_ACTIVITY"]


class DashboardData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    student_id: str
    progress: DashboardProgress
    courses: list[DashboardCourse]
    learning_paths: list[DashboardLearningPath]
    current_learning: CurrentLearning | None
    recent_activity: list[DashboardActivity]
    knowledge_summary: DashboardKnowledgeSummary
    recommendations: list[RecommendationItem]


class RecommendationList(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recommendations: list[RecommendationItem]
