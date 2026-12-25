"""Strict request and response shapes for assessments and results."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class AssessmentCreationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    level: Literal[1, 2, 3] | None = None


class SubmittedAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    question_id: str
    student_answer: str

    @field_validator("student_answer")
    @classmethod
    def non_blank_answer(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("student_answer must not be blank")
        return value


class SubmitAttemptRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    answers: list[SubmittedAnswer] = Field(min_length=1, max_length=5)


QuestionType = Literal["MCQ", "FILL_BLANK", "SHORT_ANSWER", "CODE_OUTPUT"]
