"""Deterministic Groq-first provider routing and shared validation tests."""
from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from backend.ai.gemini_client import GeminiAPIError, GeminiMalformedResponseError
from backend.ai.groq_client import GroqAPIError, GroqMalformedResponseError, GroqTimeoutError
from backend.ai.lesson_generator import (
    LessonOutputValidationError,
    _lesson_prompt,
    generate_lesson_content,
)
from backend.schemas.lesson import LessonGenerationRequest


def valid_lesson(topic="Stacks", level=1):
    return {
        "topic": topic,
        "level": level,
        "title": "Understanding Stacks",
        "objective": "Understand last-in, first-out behavior.",
        "prerequisites": [],
        "explanation": "A stack adds and removes items at its top.",
        "concepts": [{
            "name": "Stack",
            "description": "A last-in, first-out data structure.",
            "difficulty": "FOUNDATIONAL",
            "importance": 1.0,
        }],
        "examples": [],
        "important_points": [],
        "visual_requirements": [],
        "assessment_points": [],
    }


def stack_complexity_lesson():
    lesson = valid_lesson(topic="How a stack works")
    lesson.update({
        "title": "Stack Operations and Their Costs",
        "objective": "Explain stack behavior and compare common implementations.",
        "explanation": (
            "A linked-list stack has O(1) push and pop. A fixed-capacity array stack has O(1) push "
            "when space is available and O(1) pop. A dynamic-array stack has amortized O(1) push: "
            "an individual resize push can cost O(n), but occasional expensive resizes are spread "
            "across many inexpensive pushes. Ordinary end-pop is O(1)."
        ),
        "concepts": [{
            "name": "Stack",
            "description": "A LIFO collection with operations at its top.",
            "difficulty": "FOUNDATIONAL",
            "importance": 1.0,
        }],
        "examples": [
            "For a dynamic array, most pushes are O(1); a push that resizes and copies n items is O(n)."
        ],
        "important_points": [
            "Linked-list push/pop are O(1).",
            "Fixed-capacity array push is O(1) only when capacity remains; pop is O(1).",
            "Dynamic-array push is amortized O(1), with an individual resize push costing O(n); end-pop is O(1).",
        ],
        "assessment_points": [
            "Compare push costs for linked-list, fixed-capacity array, and dynamic-array stacks, including the resize case.",
            "Explain how occasional O(n) resizes can still give amortized O(1) dynamic-array push.",
        ],
    })
    return lesson


class LessonProviderFallbackTests(unittest.TestCase):
    def setUp(self):
        self.settings_patcher = patch(
            "backend.ai.lesson_generator.get_settings",
            return_value=SimpleNamespace(
                groq_api_key="test-only-groq-key", gemini_api_key="test-only-gemini-key"
            ),
        )
        self.settings_patcher.start()
        self.addCleanup(self.settings_patcher.stop)

    def _generate(self):
        return generate_lesson_content("STU_000001", "Stacks", 1, None, None)

    def test_stack_complexity_prompt_requires_consistent_implementation_specific_claims(self):
        prompt = _lesson_prompt(LessonGenerationRequest(topic="How a stack works", level=1))
        lowered = prompt.lower()
        self.assertIn("factual claims consistent across the explanation, examples", lowered)
        self.assertIn("important_points", prompt)
        self.assertIn("assessment_points", prompt)
        self.assertIn("linked-list push and pop are o(1)", lowered)
        self.assertIn("fixed-capacity array push is o(1) only when capacity is available", lowered)
        self.assertIn("dynamic-array push is amortized o(1)", lowered)
        self.assertIn("individual push during resize can be o(n)", lowered)
        self.assertIn("occasional expensive resizing is spread across many inexpensive pushes", lowered)
        self.assertIn("never claim that every stack implementation has identical costs", lowered)
        self.assertIn("complexity questions should ask learners to distinguish implementations", lowered)

    def test_consistent_stack_complexity_content_passes_shared_validation(self):
        output = stack_complexity_lesson()
        with patch(
            "backend.ai.lesson_generator.generate_groq_structured_content",
            return_value=output,
        ), patch("backend.ai.lesson_generator.generate_structured_content") as gemini:
            result = generate_lesson_content("STU_000001", "How a stack works", 1, None, None)
        self.assertEqual(result, output)
        gemini.assert_not_called()
        all_complexity_fields = " ".join(
            [result["explanation"], *result["examples"], *result["important_points"], *result["assessment_points"]]
        ).lower()
        important_points = " ".join(result["important_points"]).lower()
        assessment_points = " ".join(result["assessment_points"]).lower()
        self.assertIn("linked-list", all_complexity_fields)
        self.assertIn("fixed-capacity", all_complexity_fields)
        self.assertIn("dynamic-array", all_complexity_fields)
        self.assertIn("amortized o(1)", all_complexity_fields)
        self.assertIn("o(n)", all_complexity_fields)
        self.assertIn("resize", all_complexity_fields)
        self.assertIn("only when capacity remains", important_points)
        self.assertIn("individual resize push costing o(n)", important_points)
        self.assertIn("dynamic-array push is amortized o(1)", important_points)
        self.assertIn("compare push costs", assessment_points)
        self.assertIn("including the resize case", assessment_points)
        self.assertIn("occasional o(n) resizes", assessment_points)
        self.assertNotIn("every stack implementation has identical costs", all_complexity_fields)
        self.assertNotIn("push and pop are o(1) for all implementations", all_complexity_fields)

    def test_groq_success_does_not_call_gemini(self):
        with patch(
            "backend.ai.lesson_generator.generate_groq_structured_content",
            return_value=valid_lesson(),
        ) as groq, patch(
            "backend.ai.lesson_generator.generate_structured_content"
        ) as gemini:
            result = self._generate()
        self.assertEqual(result, valid_lesson())
        groq.assert_called_once()
        gemini.assert_not_called()

    def test_eligible_groq_timeout_falls_back_to_gemini(self):
        with patch(
            "backend.ai.lesson_generator.generate_groq_structured_content",
            side_effect=GroqTimeoutError(category="read_timeout", fallback_eligible=True),
        ) as groq, patch(
            "backend.ai.lesson_generator.generate_structured_content",
            return_value=valid_lesson(),
        ) as gemini:
            self.assertEqual(self._generate(), valid_lesson())
        groq.assert_called_once()
        gemini.assert_called_once()

    def test_noneligible_groq_model_error_does_not_call_gemini(self):
        failure = GroqAPIError(404, category="model_configuration", fallback_eligible=False)
        with patch(
            "backend.ai.lesson_generator.generate_groq_structured_content", side_effect=failure
        ) as groq, patch(
            "backend.ai.lesson_generator.generate_structured_content"
        ) as gemini:
            with self.assertRaises(GroqAPIError) as raised:
                self._generate()
        self.assertIs(raised.exception, failure)
        groq.assert_called_once()
        gemini.assert_not_called()

    def test_malformed_groq_json_falls_back_then_shared_validation_runs(self):
        with patch(
            "backend.ai.lesson_generator.generate_groq_structured_content",
            side_effect=GroqMalformedResponseError(),
        ), patch(
            "backend.ai.lesson_generator.generate_structured_content",
            return_value=valid_lesson(),
        ) as gemini:
            self.assertEqual(self._generate(), valid_lesson())
        gemini.assert_called_once()

    def test_schema_and_semantic_invalid_groq_content_falls_back_to_gemini(self):
        invalid_values = (
            {**valid_lesson(), "concepts": [{"name": "missing difficulty"}]},
            valid_lesson(topic="Different topic"),
        )
        for invalid in invalid_values:
            with self.subTest(invalid=invalid), patch(
                "backend.ai.lesson_generator.generate_groq_structured_content",
                return_value=invalid,
            ), patch(
                "backend.ai.lesson_generator.generate_structured_content",
                return_value=valid_lesson(),
            ) as gemini:
                self.assertEqual(self._generate(), valid_lesson())
                gemini.assert_called_once()

    def test_gemini_output_is_revalidated_and_both_invalid_outputs_fail(self):
        invalid = {**valid_lesson(), "concepts": [{"name": "missing difficulty"}]}
        with patch(
            "backend.ai.lesson_generator.generate_groq_structured_content", return_value=invalid
        ), patch(
            "backend.ai.lesson_generator.generate_structured_content", return_value=invalid
        ):
            with self.assertRaises(LessonOutputValidationError):
                self._generate()

    def test_noneligible_gemini_error_is_returned_without_another_provider_attempt(self):
        failure = GeminiAPIError()
        with patch(
            "backend.ai.lesson_generator.generate_groq_structured_content",
            side_effect=GroqTimeoutError(category="read_timeout", fallback_eligible=True),
        ), patch(
            "backend.ai.lesson_generator.generate_structured_content", side_effect=failure
        ) as gemini:
            with self.assertRaises(GeminiAPIError) as raised:
                self._generate()
        self.assertIs(raised.exception, failure)
        gemini.assert_called_once()

    def test_missing_gemini_preserves_groq_failure_and_malformed_output_is_controlled(self):
        timeout = GroqTimeoutError(category="read_timeout", fallback_eligible=True)
        with patch(
            "backend.ai.lesson_generator.get_settings",
            return_value=SimpleNamespace(groq_api_key="test-key", gemini_api_key=None),
        ), patch(
            "backend.ai.lesson_generator.generate_groq_structured_content", side_effect=timeout
        ), patch("backend.ai.lesson_generator.generate_structured_content") as gemini:
            with self.assertRaises(GroqTimeoutError) as raised:
                self._generate()
        self.assertIs(raised.exception, timeout)
        gemini.assert_not_called()

        with patch(
            "backend.ai.lesson_generator.get_settings",
            return_value=SimpleNamespace(groq_api_key="test-key", gemini_api_key=None),
        ), patch(
            "backend.ai.lesson_generator.generate_groq_structured_content",
            side_effect=GroqMalformedResponseError(),
        ):
            with self.assertRaises(LessonOutputValidationError) as raised:
                self._generate()
        self.assertEqual(raised.exception.category, "invalid_json")

    def test_gemini_malformed_fallback_output_is_a_validation_error(self):
        with patch(
            "backend.ai.lesson_generator.generate_groq_structured_content",
            side_effect=GroqTimeoutError(category="read_timeout", fallback_eligible=True),
        ), patch(
            "backend.ai.lesson_generator.generate_structured_content",
            side_effect=GeminiMalformedResponseError(),
        ):
            with self.assertRaises(LessonOutputValidationError) as raised:
                self._generate()
        self.assertEqual(raised.exception.category, "invalid_json")


if __name__ == "__main__":
    unittest.main()
