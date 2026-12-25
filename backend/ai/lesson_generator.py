"""Educational lesson prompting and independent Gemini-output validation."""
from __future__ import annotations

from pydantic import ValidationError

from backend.ai.groq_client import (
    GroqError,
    GroqMalformedResponseError,
    generate_structured_content as generate_groq_structured_content,
)
from backend.ai.gemini_client import (
    GeminiMalformedResponseError,
    generate_structured_content,
)
from backend.config.settings import get_settings
from backend.schemas.lesson import GeminiLessonContent, LessonGenerationRequest
from backend.utils.json_utils import validate_json_compatible


class LessonOutputValidationError(Exception):
    """Raised when structured provider data violates the frozen lesson contract."""

    def __init__(self, category: str = "schema_validation") -> None:
        super().__init__()
        self.category = category


def _validate_lesson_output(generated: dict, request: LessonGenerationRequest) -> dict:
    try:
        content = GeminiLessonContent.model_validate(generated)
    except ValidationError:
        raise LessonOutputValidationError("schema_validation") from None

    if content.topic != request.topic or content.level != request.level:
        raise LessonOutputValidationError("semantic_validation")

    result = content.model_dump(mode="json")
    try:
        validate_json_compatible(result)
    except ValueError:
        raise LessonOutputValidationError("schema_validation") from None
    return result


def _gemini_is_configured() -> bool:
    key = get_settings().gemini_api_key
    return isinstance(key, str) and bool(key.strip())


def _generate_gemini_fallback(
    prompt: str,
    request: LessonGenerationRequest,
    groq_failure: Exception,
) -> dict:
    """Use Gemini only after the Groq-first path has an eligible failure."""
    if not _gemini_is_configured():
        if isinstance(groq_failure, GroqMalformedResponseError):
            raise LessonOutputValidationError("invalid_json") from None
        raise groq_failure
    try:
        generated = generate_structured_content(prompt, GeminiLessonContent)
    except GeminiMalformedResponseError:
        raise LessonOutputValidationError("invalid_json") from None
    return _validate_lesson_output(generated, request)


def _lesson_prompt(request: LessonGenerationRequest) -> str:
    return (
        "Create a detailed, coherent, useful educational lesson for the student's exact request. "
        "Return only JSON matching the supplied response schema; include every required field and no extra fields. "
        "Use the exact requested topic and integer learning level. Learning levels are "
        "1=beginner/intuitive, 2=college/technical, 3=advanced/deep. "
        "Build the explanation in a logical progression: establish only necessary prerequisites, "
        "define key terms before using them, explain the central idea and how it works, then connect "
        "the explanation to useful examples and a concise takeaway. Match vocabulary, depth, and "
        "assumptions to the requested level. Examples should be relevant and worked through clearly; "
        "avoid repetition, generic filler, unsupported claims, and invented facts. Keep each field "
        "focused on its educational purpose. Preserve the four required JSON-compatible array fields "
        "and use useful content in them where appropriate without adding undocumented item fields. "
        "Keep factual claims consistent across the explanation, examples, important_points, "
        "visual_requirements, and assessment_points; no secondary field may contradict or overstate "
        "the explanation. When discussing stack complexity, state the implementation and conditions: "
        "linked-list push and pop are O(1); fixed-capacity array push is O(1) only when capacity is "
        "available, and pop is O(1); dynamic-array push is amortized O(1), while an individual push "
        "during resize can be O(n), and ordinary end-pop is O(1). Explain that amortized O(1) means "
        "occasional expensive resizing is spread across many inexpensive pushes. Never claim that "
        "every stack implementation has identical costs or state without qualification that all "
        "pushes are O(1). Important points and assessment_points must preserve these same conditions; "
        "complexity questions should ask learners to distinguish implementations and account for resizing. "
        "For every proposed concept include an intrinsic difficulty exactly one of "
        "FOUNDATIONAL, INTERMEDIATE, ADVANCED; do not derive it from lesson level. "
        "Set each concept's importance from 0.0 through 1.0. Do not include IDs, ownership, "
        "status, persistence metadata, or fields outside the schema.\n\n"
        f"Validated request:\n{request.model_dump_json()}"
    )


def generate_lesson_content(
    student_id: str,
    topic: str,
    level: int,
    student_input: str | None,
    notes: str | None,
) -> dict:
    """Generate lesson JSON and validate its exact shape and request alignment."""
    # Identity is deliberately not sent to Gemini; it comes from the signed session.
    _ = student_id
    try:
        request = LessonGenerationRequest(
            topic=topic,
            level=level,
            student_input=student_input,
            notes=notes,
        )
    except ValidationError:
        raise LessonOutputValidationError from None

    prompt = _lesson_prompt(request)
    groq_failure: Exception | None = None
    try:
        generated = generate_groq_structured_content(prompt, GeminiLessonContent)
    except GroqMalformedResponseError as exc:
        groq_failure = exc
    except GroqError as exc:
        if not exc.fallback_eligible:
            raise
        groq_failure = exc

    if groq_failure is not None:
        return _generate_gemini_fallback(prompt, request, groq_failure)

    try:
        return _validate_lesson_output(generated, request)
    except LessonOutputValidationError as exc:
        # Provider output failures are kept distinct from transport failures.
        # The independent Gemini fallback must pass the same canonical checks.
        return _generate_gemini_fallback(prompt, request, exc)
