"""Strict request contracts for the video-generation API."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict


class VideoGenerationRequest(BaseModel):
    """Optional level selector; identity always comes from the session/path."""

    model_config = ConfigDict(extra="forbid", strict=True)

    level: Literal[1, 2, 3] | None = None


VideoJobStatus = Literal[
    "QUEUED",
    "PLANNING",
    "RENDERING_SCENE_PREVIEWS",
    "SCENES_RENDERED",
    "GENERATING_AUDIO",
    "RENDERING_SCENES",
    "GENERATING_SUBTITLES",
    "ASSEMBLING",
    "COMPLETED",
    "FAILED",
]


class VideoGenerationData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    generation_job_id: str
    lesson_id: str
    video_plan_id: str | None
    status: VideoJobStatus
    progress_percent: float


class VideoGenerationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    success: Literal[True] = True
    data: VideoGenerationData
    error: None = None


class GenerationJobStatusData(VideoGenerationData):
    job_type: Literal["VIDEO"]
    error_message: str | None = None


class GenerationJobStatusResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    success: Literal[True] = True
    data: GenerationJobStatusData
    error: None = None


class LessonVideoStatusData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    generation_job_id: str
    status: VideoJobStatus
    final_video_path: str | None = None


class LessonVideoStatusResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    success: Literal[True] = True
    data: LessonVideoStatusData
    error: None = None
