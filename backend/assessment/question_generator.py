"""Generate and validate assessment question proposals at the AI boundary."""
from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from backend.ai.gemini_client import (
    GeminiMalformedResponseError,
    generate_structured_content as generate_gemini_structured_content,
)
from backend.ai.groq_client import (
    GroqConfigurationError,
    GroqError,
    generate_structured_content as generate_groq_structured_content,
)


class AssessmentQuestionGenerationError(Exception):
    """Provider output did not satisfy the assessment question contract."""


class QuestionProposal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    concept_name: str
    question_type: Literal["MCQ", "FILL_BLANK", "SHORT_ANSWER", "CODE_OUTPUT"]
    question_text: str
    options: list[str] | None
    correct_answer: str
    explanation: str
    marks: float = Field(gt=0, allow_inf_nan=False)

    @field_validator("concept_name", "question_text", "correct_answer", "explanation")
    @classmethod
    def required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("assessment question text fields must not be blank")
        return value

    @field_validator("options")
    @classmethod
    def valid_options(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        cleaned = [item.strip() for item in value]
        if any(not item for item in cleaned):
            raise ValueError("MCQ options must not be blank")
        if len({item.casefold() for item in cleaned}) != len(cleaned):
            raise ValueError("MCQ options must be unique")
        return cleaned

    @model_validator(mode="after")
    def options_match_type(self):
        if self.question_type == "MCQ":
            if self.options is None or len(self.options) < 2:
                raise ValueError("MCQ questions require at least two options")
            if self.correct_answer not in self.options:
                raise ValueError("MCQ correct_answer must match an option")
        elif self.options is not None:
            raise ValueError("non-MCQ questions must not include options")
        return self


class QuestionSet(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    questions: list[QuestionProposal]


_CODE_BLOCK = re.compile(r"```[A-Za-z0-9_+#.-]*\s*\n(?P<code>.*?)\n```", re.DOTALL)
_OUTPUT_QUESTION = re.compile(
    r"\b(?:what|which)\b.{0,160}\b(?:output|print(?:s|ed)?|return(?:s|ed)?|execution result|result)\b"
    r"|\b(?:determine|predict|state)\b.{0,160}\b(?:output|print(?:s|ed)?|return(?:s|ed)?|execution result|result)\b",
    re.IGNORECASE | re.DOTALL,
)


def _normalize_name(value: str) -> str:
    return " ".join(value.strip().lower().split())


def _assessment_prompt(lesson: dict, concepts: list[dict]) -> str:
    safe_concepts = [
        {"name": item["name"], "description": item["description"]}
        for item in concepts
    ]
    return (
        "Create exactly five clear questions that assess the supplied lesson. "
        "Use only these question types and apply their meanings precisely: "
        "MCQ asks the learner to select one answer from options; FILL_BLANK asks for a missing word or short phrase; "
        "SHORT_ANSWER asks for a concise conceptual explanation or answer; CODE_OUTPUT asks the learner to determine "
        "the output or execution result of actual code. For CODE_OUTPUT, include one concrete, non-empty fenced code "
        "snippet in question_text and ask what that code outputs, prints, returns, or produces when run. "
        "Never label a conceptual or scenario-based question CODE_OUTPUT unless it includes code and asks for its result; "
        "use MCQ, FILL_BLANK, or SHORT_ANSWER for those questions. "
        "For each question choose exactly one concept by copying its exact name into concept_name. "
        "Do not provide IDs, ownership, status, difficulty, scores, or fields outside the schema. "
        "For MCQ provide at least two distinct options and make correct_answer exactly one option. "
        "For other types set options to null. Keep exactly five questions and answers faithful to the lesson.\n\n"
        f"Lesson content:\n{lesson}\n\nAvailable lesson concepts:\n{safe_concepts}"
    )


def _has_code_output_content(question_text: str) -> bool:
    """Require a concrete fenced snippet followed by an output/result question."""
    blocks = list(_CODE_BLOCK.finditer(question_text))
    if len(blocks) != 1 or not blocks[0].group("code").strip():
        return False
    return bool(_OUTPUT_QUESTION.search(question_text[blocks[0].end():]))


def _validate_question_output(generated: dict, normalized_names: list[str]) -> list[dict]:
    try:
        question_set = QuestionSet.model_validate(generated, strict=True)
        if len(question_set.questions) != 5:
            raise ValueError("exactly five questions are required")
        available = set(normalized_names)
        result = [question.model_dump(mode="json") for question in question_set.questions]
        if any(_normalize_name(question["concept_name"]) not in available for question in result):
            raise ValueError("question refers to a concept outside the lesson")
        if any(
            question["question_type"] == "CODE_OUTPUT"
            and not _has_code_output_content(question["question_text"])
            for question in result
        ):
            raise ValueError("CODE_OUTPUT questions must contain code and ask for its result")
        return result
    except (GeminiMalformedResponseError, ValidationError, KeyError, TypeError, ValueError):
        raise AssessmentQuestionGenerationError from None


def _generate_gemini_questions(prompt: str, normalized_names: list[str]) -> list[dict]:
    try:
        generated = generate_gemini_structured_content(prompt, QuestionSet)
    except GeminiMalformedResponseError:
        raise AssessmentQuestionGenerationError from None
    return _validate_question_output(generated, normalized_names)


def generate_assessment_questions(lesson: dict, concepts: list[dict]) -> list[dict]:
    """Return five validated proposals; canonical IDs are assigned by the service."""
    if not isinstance(lesson, dict) or not isinstance(concepts, list) or not concepts:
        raise AssessmentQuestionGenerationError
    try:
        normalized_names = [_normalize_name(item["name"]) for item in concepts]
        if any(not name for name in normalized_names) or len(set(normalized_names)) != len(normalized_names):
            raise ValueError("lesson concepts must have distinct nonblank names")
        prompt = _assessment_prompt(lesson, concepts)
    except (KeyError, TypeError, ValueError):
        raise AssessmentQuestionGenerationError from None

    try:
        generated = generate_groq_structured_content(prompt, QuestionSet)
    except GroqError as exc:
        # Missing local Groq configuration is an operator/setup problem, not
        # a provider failure. Do not hide it by silently selecting Gemini.
        if isinstance(exc, GroqConfigurationError) or not exc.fallback_eligible:
            raise
        return _generate_gemini_questions(prompt, normalized_names)

    try:
        return _validate_question_output(generated, normalized_names)
    except AssessmentQuestionGenerationError:
        # Provider output validation failures are eligible for one task-level
        # fallback. The Gemini result passes through the same validator.
        return _generate_gemini_questions(prompt, normalized_names)
