"""Strict request contract for recording verified lesson progress."""
from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator


class LessonProgressUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    video_watched: StrictBool
    video_completed: StrictBool
    assessment_completed: StrictBool
    progress_percent: float = Field(ge=0, le=100, allow_inf_nan=False)

    @model_validator(mode="before")
    @classmethod
    def reject_boolean_percentage(cls, value):
        if isinstance(value, dict):
            percentage = value.get("progress_percent")
            if isinstance(percentage, bool) or not isinstance(percentage, (int, float)):
                raise ValueError("progress_percent must be numeric")
        return value
