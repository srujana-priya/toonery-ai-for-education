"""Deterministic tests for the Groq/Gemini video planner boundary (mocked)."""
from __future__ import annotations

import unittest
from unittest.mock import patch

from backend.ai import video_planner
from backend.ai.gemini_client import GeminiAPIError, GeminiConfigurationError, GeminiMalformedResponseError
from backend.ai.groq_client import GroqAPIError, GroqConfigurationError, GroqMalformedResponseError, GroqTimeoutError
from backend.ai.video_planner import (
    VideoPlanInputError, VideoPlanOutputError, create_internal_video_plan,
    create_video_plan, get_video_planner_diagnostics,
)
from backend.video.scene_validator import validate_video_plan


def lesson_content(level: int = 2) -> dict:
    return {
        "topic": "Arrays",
        "level": level,
        "title": "Understanding Arrays",
        "objective": "Understand indexed collections.",
        "prerequisites": [],
        "explanation": "An array stores values in indexed positions.",
        "concepts": [{
            "name": "Array",
            "description": "An indexed collection.",
            "difficulty": "FOUNDATIONAL",
            "importance": 1.0,
        }],
        "examples": [{"description": "Read the value at index zero."}],
        "important_points": ["The index identifies a position in the collection."],
        "visual_requirements": [{"note": "Show positions"}],
        "assessment_points": [],
    }


def sparse_lesson_content(level: int = 2) -> dict:
    lesson = lesson_content(level)
    lesson["examples"] = []
    lesson["important_points"] = []
    return lesson


def proposal() -> dict:
    return {
        "title": "Array positions",
        "scenes": [{
            "purpose": "Introduce an array position.",
            "beats": [{
                "narration": "An array stores values at indexed positions.",
                "visuals": [{
                    "operation": "CREATE",
                    "primitive": {
                        "type": "CODE",
                        "id": "code_example",
                        "data": {"lines": ["values[0] = 7", "print(values[0])"]},
                        "target": None,
                        "position": {},
                        "style": {},
                        "animation": {"kind": "FADE_IN"},
                        "duration": 1.0,
                    },
                }],
                "emphasis": [],
            }],
            "target_duration": 4.0,
            "transitions": [{"action": "RESET", "primitive_ids": []}],
        }],
    }


def stack_proposal() -> dict:
    stack = {
        "type": "STACK", "id": "stack_main", "data": {"items": []}, "target": None,
        "position": {}, "style": {}, "animation": {"kind": "FADE_IN"}, "duration": 1.0,
    }
    return {
        "title": "Stack operations",
        "scenes": [{
            "purpose": "Show a stack and push an item.",
            "beats": [
                {"narration": "A stack stores items from bottom to top.",
                 "visuals": [{"operation": "CREATE", "primitive": stack}], "emphasis": []},
                {"narration": "Push adds an item at the top.",
                 "visuals": [{"operation": "STACK_ACTION", "id": "stack_main", "action": "PUSH",
                             "before_items": [], "item": "A", "after_items": ["A"]}], "emphasis": []},
            ],
            "target_duration": 5.0,
            "transitions": [{"action": "RESET", "primitive_ids": []}],
        }],
    }


class VideoPlannerTests(unittest.TestCase):
    def setUp(self):
        self.provider = patch.object(video_planner, "generate_groq_structured_content", return_value=proposal())
        self.provider_mock = self.provider.start()
        self.addCleanup(self.provider.stop)
        self.gemini = patch.object(video_planner, "generate_gemini_structured_content", return_value=proposal())
        self.gemini_mock = self.gemini.start()
        self.addCleanup(self.gemini.stop)
        self.plan_id = patch("backend.video.scene_validator.generate_video_plan_id", return_value="VPL_000123")
        self.scene_id = patch("backend.video.scene_validator.generate_video_scene_id", return_value="SCN_000123")
        self.plan_id.start()
        self.scene_id.start()
        self.addCleanup(self.plan_id.stop)
        self.addCleanup(self.scene_id.stop)

    def test_success_uses_canonical_validator_and_trusted_ids(self):
        with patch.object(video_planner, "validate_video_plan", wraps=validate_video_plan) as validator:
            result = create_video_plan(lesson_content(), student_id="STU_000456", lesson_id="LES_000789")

        self.assertEqual(result["student_id"], "STU_000456")
        self.assertEqual(result["lesson_id"], "LES_000789")
        self.assertEqual(result["video_plan_id"], "VPL_000123")
        self.assertEqual(result["scenes"][0]["scene_id"], "SCN_000123")
        args, kwargs = validator.call_args
        self.assertEqual(args[1:], ("STU_000456", "LES_000789"))
        self.assertEqual(kwargs, {})
        expected_proposal = {**proposal(), "visual_style": "REFERENCE_EDITORIAL", "pacing_preset": "BALANCED"}
        self.assertEqual(args[0], expected_proposal)
        self.gemini_mock.assert_not_called()
        self.assertEqual(result["visual_style"], "REFERENCE_EDITORIAL")
        self.assertEqual(result["pacing_preset"], "BALANCED")
        prompt, response_schema = self.provider_mock.call_args.args
        self.assertIn('"level":2', prompt)
        self.assertIn("literal educational display text only", prompt)
        self.assertIn("CARRY", prompt)
        self.assertIn("REFERENCE_EDITORIAL", prompt)
        self.assertIn("visual languages rather than topic-specific templates", prompt)
        self.assertIn("TECHNICAL_SCHEMATIC", prompt)
        self.assertIn("CREATE, UPDATE, TRANSFORM, REMOVE, or `STACK_ACTION`", prompt)
        self.assertIn("NONE or omitted kind is immediate", prompt)
        self.assertIn("or omit both", prompt)
        self.assertIn("Do not use other contract-defined primitive types", prompt)
        self.assertNotIn("TREE {root_id", prompt)
        self.assertNotIn("QUEUE {items", prompt)
        schema = response_schema.model_json_schema()
        self.assertEqual(set(schema["required"]), {"title", "scenes"})
        self.assertEqual(response_schema.__name__, "_VideoPlanProposal")

    def test_planner_selection_is_validated_and_preserved(self):
        chosen = {**proposal(), "visual_style": "REFERENCE_EDITORIAL", "pacing_preset": "DYNAMIC"}
        self.provider_mock.return_value = chosen
        result = create_video_plan(lesson_content(), student_id="STU_000456", lesson_id="LES_000789")
        self.assertEqual(result["visual_style"], "REFERENCE_EDITORIAL")
        self.assertEqual(result["pacing_preset"], "DYNAMIC")

        chosen["visual_style"] = "TECHNICAL_SCHEMATIC"
        self.provider_mock.return_value = chosen
        result = create_video_plan(lesson_content(), student_id="STU_000456", lesson_id="LES_000789")
        self.assertEqual(result["visual_style"], "TECHNICAL_SCHEMATIC")

        chosen = {**proposal(), "visual_style": "INFOGRAPHIC"}
        self.provider_mock.return_value = chosen
        self.gemini_mock.return_value = chosen
        result = create_video_plan(lesson_content(), student_id="STU_000456", lesson_id="LES_000789")
        self.assertEqual(result["title"], lesson_content()["title"])
        self.assertEqual(result["visual_style"], video_planner.DEFAULT_GENERATION_RENDER_STYLE)

        chosen = {**proposal(), "visual_style": "UNSUPPORTED_STYLE", "pacing_preset": "DYNAMIC"}
        self.provider_mock.return_value = chosen
        self.gemini_mock.return_value = chosen
        result = create_video_plan(lesson_content(), student_id="STU_000456", lesson_id="LES_000789")
        self.assertEqual(result["title"], lesson_content()["title"])
        self.assertEqual(result["visual_style"], video_planner.DEFAULT_GENERATION_RENDER_STYLE)

    def test_malformed_provider_responses_use_internal_plan_when_source_is_sufficient(self):
        self.provider_mock.return_value = []
        result = create_video_plan(lesson_content(), student_id="STU_000001", lesson_id="LES_000001")
        self.assertEqual(result["lesson_id"], "LES_000001")

        self.provider_mock.side_effect = GroqMalformedResponseError()
        self.gemini_mock.side_effect = GeminiMalformedResponseError()
        result = create_video_plan(lesson_content(), student_id="STU_000001", lesson_id="LES_000001")
        self.assertEqual(result["status"], "VALIDATED")

    def test_provider_errors_remain_safe_typed_failures(self):
        self.provider_mock.side_effect = GroqAPIError(400, fallback_eligible=False)
        self.gemini_mock.reset_mock()
        result = create_video_plan(lesson_content(), student_id="STU_000001", lesson_id="LES_000001")
        self.assertEqual(result["status"], "VALIDATED")
        self.assertEqual(result["scenes"][0]["beats"][0]["narration"], "Understand indexed collections.")
        self.gemini_mock.assert_not_called()

    def test_groq_http_400_metadata_is_preserved_without_lesson_or_secret_text(self):
        secret = "gsk_test_secret_0123456789abcdef"
        private_lesson_text = lesson_content()["explanation"]
        private_fragment = private_lesson_text[4:22]
        self.provider_mock.side_effect = GroqAPIError(
            400, category="invalid_request", provider_code="bad_request",
            provider_message=f"Rejected {secret}: excerpt {private_fragment}. " + ("x" * 900),
            request_id="req-safe-400", fallback_eligible=False,
        )
        self.gemini_mock.reset_mock()
        sparse = sparse_lesson_content()
        with self.assertRaises(VideoPlanInputError) as raised:
            create_video_plan(sparse, student_id="STU_000001", lesson_id="LES_000001")
        diagnostic = get_video_planner_diagnostics(raised.exception)
        event = diagnostic["attempts"][0]
        self.assertEqual(event["provider"], "GROQ")
        self.assertEqual(event["http_status"], 400)
        self.assertEqual(event["category"], "invalid_request")
        self.assertEqual(event["provider_code"], "bad_request")
        self.assertEqual(event["request_id"], "req-safe-400")
        self.assertEqual(event["failure_stage"], "GROQ_REQUEST")
        self.assertFalse(event["retryable"])
        self.assertFalse(event["fallback_attempted"])
        self.assertLessEqual(len(event["provider_message"]), 500)
        self.assertNotIn(secret, event["provider_message"])
        self.assertNotIn(private_lesson_text, event["provider_message"])
        self.assertNotIn(private_fragment, event["provider_message"])
        self.gemini_mock.assert_not_called()

    def test_groq_http_200_malformed_json_is_distinguished_from_request_rejection(self):
        self.provider_mock.side_effect = GroqMalformedResponseError()
        self.gemini_mock.side_effect = GeminiAPIError(
            diagnostic={"http_status": 401, "category": "unauthenticated", "provider_code": "UNAUTHENTICATED", "provider_message": "denied"},
            attempts=[{"http_status": 401, "category": "unauthenticated", "provider_code": "UNAUTHENTICATED", "provider_message": "denied", "retryable": False}],
        )
        with self.assertRaises(VideoPlanInputError) as raised:
            create_video_plan(sparse_lesson_content(), student_id="STU_000001", lesson_id="LES_000001")
        diagnostic = get_video_planner_diagnostics(raised.exception)
        groq_event = diagnostic["attempts"][0]
        self.assertEqual(groq_event["http_status"], 200)
        self.assertEqual(groq_event["failure_stage"], "GROQ_PARSE")
        self.assertEqual(groq_event["category"], "invalid_json")
        self.assertTrue(groq_event["fallback_attempted"])
        self.assertTrue(diagnostic["fallback_attempted"])

    def test_valid_groq_json_rejected_by_plan_validator_has_distinct_diagnostic(self):
        self.provider_mock.return_value = {"malformed": "but valid JSON object"}
        self.gemini_mock.side_effect = GeminiAPIError(
            diagnostic={"http_status": 504, "category": "deadline_exceeded", "provider_message": "timed out"},
            attempts=[{"http_status": 504, "category": "deadline_exceeded", "provider_message": "timed out", "retryable": True}],
        )
        with self.assertRaises(VideoPlanInputError) as raised:
            create_video_plan(sparse_lesson_content(), student_id="STU_000001", lesson_id="LES_000001")
        diagnostic = get_video_planner_diagnostics(raised.exception)
        groq_event = diagnostic["attempts"][0]
        self.assertEqual(groq_event["http_status"], 200)
        self.assertEqual(groq_event["failure_stage"], "GROQ_VALIDATION")
        self.assertEqual(groq_event["category"], "proposal_validation")
        self.assertEqual(diagnostic["attempts"][1]["failure_stage"], "GEMINI_REQUEST")
        self.assertTrue(diagnostic["fallback_attempted"])

    def test_canonical_target_failure_logs_only_rule_code_and_field_path(self):
        invalid = proposal()
        primitive = invalid["scenes"][0]["beats"][0]["visuals"][0]["primitive"]
        primitive["type"] = "POINTER"
        primitive["data"] = {"label": "top"}
        primitive["target"] = "private-content-as-id"
        self.provider_mock.return_value = invalid
        self.gemini_mock.side_effect = GeminiAPIError(
            attempts=[{"http_status": 401, "category": "unauthenticated", "retryable": False}]
        )
        with self.assertRaises(VideoPlanInputError) as raised:
            create_video_plan(sparse_lesson_content(), student_id="STU_000001", lesson_id="LES_000001")
        groq_event = get_video_planner_diagnostics(raised.exception)["attempts"][0]
        self.assertEqual(groq_event["failure_stage"], "GROQ_VALIDATION")
        self.assertEqual(groq_event["validation_issues"][0], {
            "rule_code": "TARGET_REFERENCE_INVALID",
            "field": "scenes[0].beats[0].visuals[0].primitive.target",
            "scene_index": 0,
            "operation_index": 0,
        })
        serialized = str(groq_event)
        self.assertNotIn("private-content-as-id", serialized)
        self.assertNotIn("must reference a live primitive", serialized)

    def test_timed_action_violation_is_reported_and_remains_rejected(self):
        invalid = proposal()
        invalid["scenes"][0]["beats"][0]["visuals"][0]["primitive"]["animation"] = {"kind": "NONE"}
        with self.assertRaises(VideoPlanOutputError) as raised:
            video_planner._validate_provider_proposal(
                invalid, student_id="STU_000001", lesson_id="LES_000001"
            )
        self.assertEqual(raised.exception.diagnostic_issues[0], {
            "rule_code": "BEAT_TIMED_ACTION_COUNT",
            "field": "scenes[0].beats[0]",
            "scene_index": 0,
        })

    def test_stack_state_failure_has_safe_path_and_rule_code(self):
        invalid = stack_proposal()
        invalid["scenes"][0]["beats"][1]["visuals"][0]["before_items"] = ["different"]
        self.provider_mock.return_value = invalid
        self.gemini_mock.side_effect = GeminiAPIError()
        sparse = sparse_lesson_content()
        with self.assertRaises(VideoPlanInputError) as raised:
            create_video_plan(sparse, student_id="STU_000001", lesson_id="LES_000001")
        issue = get_video_planner_diagnostics(raised.exception)["attempts"][0]["validation_issues"][0]
        self.assertEqual(issue["rule_code"], "STACK_ACTION_STATE_INVALID")
        self.assertEqual(issue["field"], "scenes[0].beats[1].visuals[0].before_items")
        self.assertEqual(issue["scene_index"], 0)
        self.assertEqual(issue["operation_index"], 0)

    def test_unknown_provider_field_is_not_copied_into_diagnostic_path(self):
        invalid = proposal()
        invalid["scenes"][0]["beats"][0]["visuals"][0]["primitive"]["style"] = {
            "private-lesson-fragment": "#123456"
        }
        self.provider_mock.return_value = invalid
        self.gemini_mock.side_effect = GeminiAPIError()
        sparse = sparse_lesson_content()
        with self.assertRaises(VideoPlanInputError) as raised:
            create_video_plan(sparse, student_id="STU_000001", lesson_id="LES_000001")
        issue = get_video_planner_diagnostics(raised.exception)["attempts"][0]["validation_issues"][0]
        self.assertEqual(issue["rule_code"], "UNSUPPORTED_FIELD")
        self.assertTrue(issue["field"].endswith(".style.unknown"))
        self.assertNotIn("private-lesson-fragment", str(issue))

    def test_eligible_groq_failure_falls_back_to_gemini_once(self):
        self.provider_mock.side_effect = GroqTimeoutError(category="read_timeout", fallback_eligible=True)
        result = create_video_plan(lesson_content(), student_id="STU_000001", lesson_id="LES_000001")
        self.assertEqual(result["lesson_id"], "LES_000001")
        self.provider_mock.assert_called_once()
        self.gemini_mock.assert_called_once()

    def test_both_providers_failing_uses_validated_internal_plan_when_content_is_sufficient(self):
        self.provider_mock.side_effect = GroqTimeoutError(category="read_timeout", fallback_eligible=True)
        self.gemini_mock.side_effect = GeminiAPIError("provider detail")
        result = create_video_plan(lesson_content(), student_id="STU_000001", lesson_id="LES_000001")
        self.provider_mock.assert_called_once()
        self.gemini_mock.assert_called_once()
        self.assertEqual(result["status"], "VALIDATED")
        self.assertEqual(result["scenes"][-1]["transitions"], [{"action": "RESET", "primitive_ids": []}])

    def test_missing_groq_configuration_advances_to_gemini(self):
        self.provider_mock.side_effect = GroqConfigurationError()
        result = create_video_plan(lesson_content(), student_id="STU_000001", lesson_id="LES_000001")
        self.gemini_mock.assert_called_once()
        self.assertEqual(result["lesson_id"], "LES_000001")

    def test_missing_external_provider_configuration_uses_internal_plan_without_network(self):
        self.provider_mock.side_effect = GroqConfigurationError()
        self.gemini_mock.side_effect = GeminiConfigurationError()
        result = create_video_plan(lesson_content(), student_id="STU_000001", lesson_id="LES_000001")
        self.provider_mock.assert_called_once()
        self.gemini_mock.assert_called_once()
        self.assertEqual(result["status"], "VALIDATED")

    def test_invalid_groq_and_gemini_proposals_use_validated_internal_plan(self):
        self.provider_mock.return_value = {"invalid": "proposal"}
        self.gemini_mock.return_value = {"invalid": "proposal"}
        result = create_video_plan(lesson_content(), student_id="STU_000001", lesson_id="LES_000001")
        self.provider_mock.assert_called_once()
        self.gemini_mock.assert_called_once()
        self.assertEqual(result["status"], "VALIDATED")
        self.assertNotEqual(result["title"], "invalid")

    def test_valid_stack_actions_are_accepted_by_planner_boundary(self):
        stack = stack_proposal()
        self.provider_mock.return_value = stack
        result = create_video_plan(lesson_content(), student_id="STU_000001", lesson_id="LES_000001")
        self.assertEqual(result["scenes"][0]["beats"][1]["visual_start"], 1)
        self.assertEqual(result["scenes"][0]["visuals"][1]["operation"], "STACK_ACTION")
        self.gemini_mock.assert_not_called()

    def test_invalid_trusted_ids_fail_before_either_provider(self):
        with self.assertRaises(VideoPlanInputError):
            create_video_plan(lesson_content(), student_id="not-a-student", lesson_id="LES_000001")
        self.provider_mock.assert_not_called()
        self.gemini_mock.assert_not_called()

    def test_validator_rejection_never_returns_proposal_as_valid(self):
        invalid = proposal()
        invalid["scenes"][0]["scene_id"] = "SCN_999999"
        with self.assertRaises(VideoPlanOutputError) as caught:
            video_planner._validate_provider_proposal(
                invalid, student_id="STU_000001", lesson_id="LES_000001"
            )
        self.assertEqual(str(caught.exception), "Provider's video-plan proposal failed validation.")

    def test_code_lines_are_preserved_as_literal_data(self):
        result = create_video_plan(lesson_content(), student_id="STU_000001", lesson_id="LES_000001")
        lines = result["scenes"][0]["visuals"][0]["primitive"]["data"]["lines"]
        self.assertEqual(lines, ["values[0] = 7", "print(values[0])"])

    def test_unsupported_render_type_is_rejected_before_validator_assigns_ids(self):
        unsupported = proposal()
        unsupported["scenes"][0]["beats"][0]["visuals"][0]["primitive"]["type"] = "TREE"
        with patch("backend.video.scene_validator.generate_video_plan_id") as plan_id, \
             patch("backend.video.scene_validator.generate_video_scene_id") as scene_id:
            with self.assertRaisesRegex(VideoPlanOutputError, "unsupported by the current renderer") as raised:
                video_planner._validate_provider_proposal(
                    unsupported, student_id="STU_000001", lesson_id="LES_000001"
                )
        self.assertEqual(raised.exception.diagnostic_issues[0], {
            "rule_code": "PRIMITIVE_NOT_RENDERABLE",
            "field": "scenes[0].beats[0].visuals[0]",
            "scene_index": 0,
            "operation_index": 0,
        })
        self.assertNotIn("TREE", str(raised.exception.diagnostic_issues))
        plan_id.assert_not_called()
        scene_id.assert_not_called()

    def test_missing_or_invalid_explicit_lesson_level_is_rejected_before_provider(self):
        invalid = lesson_content()
        del invalid["level"]
        with self.assertRaises(VideoPlanInputError):
            create_video_plan(invalid, student_id="STU_000001", lesson_id="LES_000001")
        self.provider_mock.assert_not_called()
        invalid = lesson_content(level=4)
        with self.assertRaises(VideoPlanInputError):
            create_video_plan(invalid, student_id="STU_000001", lesson_id="LES_000001")
        self.provider_mock.assert_not_called()

    def test_internal_plan_uses_source_sections_level_and_canonical_validator_without_provider(self):
        lesson = lesson_content(level=1)
        lesson["concepts"].append({
            "name": "Advanced concept", "description": "Advanced material.",
            "difficulty": "ADVANCED", "importance": 0.5,
        })
        with patch.object(video_planner, "generate_groq_structured_content") as groq, patch.object(
            video_planner, "generate_gemini_structured_content"
        ) as gemini, patch("backend.video.scene_validator.generate_video_plan_id", return_value="VPL_000456"), \
             patch("backend.video.scene_validator.generate_video_scene_id", side_effect=[f"SCN_{i:06d}" for i in range(1, 8)]):
            result = create_internal_video_plan(
                lesson, student_id="STU_000001", lesson_id="LES_000001",
                student_notes="Keep the explanation concise.",
            )
        groq.assert_not_called()
        gemini.assert_not_called()
        self.assertEqual(result["status"], "VALIDATED")
        self.assertEqual(result["title"], lesson["title"])
        self.assertEqual(len(result["scenes"]), 6)
        self.assertIn("examples", " ".join(scene["purpose"] for scene in result["scenes"]))
        narrations = [beat["narration"] for scene in result["scenes"] for beat in scene["beats"]]
        self.assertTrue(any("Read the value at index zero." in text for text in narrations))
        self.assertTrue(any("Keep the explanation concise." in text for text in narrations))
        self.assertTrue(any("An array stores values in indexed positions." in text for text in narrations))
        self.assertTrue(any("The index identifies a position" in text for text in narrations))
        self.assertFalse(any("Advanced material." in text for text in narrations))
        for scene in result["scenes"]:
            self.assertEqual(scene["transitions"], [{"action": "RESET", "primitive_ids": []}])
            for beat in scene["beats"]:
                operations = scene["visuals"][beat["visual_start"]:beat["visual_end"]]
                self.assertEqual(len(operations), 1)
                operation = operations[0]
                if operation["operation"] == "CREATE":
                    self.assertEqual(operation["primitive"]["type"], "TEXT")
                else:
                    self.assertEqual(operation["operation"], "UPDATE")
        self.assertEqual(len({scene["scene_id"] for scene in result["scenes"]}), 6)
        self.assertEqual(result["pacing_preset"], "CALM")

    def test_internal_plan_rejects_insufficient_source_material(self):
        lesson = lesson_content()
        lesson["examples"] = []
        with self.assertRaisesRegex(VideoPlanInputError, "insufficient.*examples"):
            create_internal_video_plan(lesson, student_id="STU_000001", lesson_id="LES_000001")

    def test_internal_plan_assigns_distinct_primitive_ids_to_each_source_item(self):
        lesson = lesson_content(level=1)
        lesson["concepts"].append({
            "name": "Index range",
            "description": "An index identifies a single position within the collection.",
            "difficulty": "FOUNDATIONAL",
            "importance": 0.8,
        })
        lesson["examples"].append({
            "description": "Read the value at index one from the collection.",
        })
        result = create_internal_video_plan(
            lesson, student_id="STU_000001", lesson_id="LES_000001"
        )
        created_ids = [
            operation["primitive"]["id"]
            for scene in result["scenes"]
            for operation in scene["visuals"]
            if operation["operation"] == "CREATE"
        ]
        self.assertEqual(len(created_ids), len(set(created_ids)))
        self.assertEqual(len(created_ids), 7)

    def test_json_validation_400_advances_to_gemini_then_internal_on_gemini_failure(self):
        self.provider_mock.side_effect = GroqAPIError(
            400, category="invalid_json_output", provider_code="json_validate_failed",
            fallback_eligible=True,
        )
        self.gemini_mock.side_effect = GeminiAPIError()
        result = create_video_plan(lesson_content(), student_id="STU_000001", lesson_id="LES_000001")
        self.gemini_mock.assert_called_once()
        self.assertEqual(result["status"], "VALIDATED")


if __name__ == "__main__":
    unittest.main()
