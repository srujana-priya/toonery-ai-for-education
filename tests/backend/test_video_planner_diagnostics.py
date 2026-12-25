"""Tests for durable storage of already-sanitized planner diagnostics."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.ai import video_planner
from backend.ai.groq_client import GroqAPIError
from backend.ai.video_planner import VideoPlanInputError, create_video_plan, get_video_planner_diagnostics
from backend.video.planner_diagnostics import persist_video_planner_diagnostics


class PlannerDiagnosticPersistenceTests(unittest.TestCase):
    def setUp(self):
        # Keep temporary writes under the authorized project workspace; the
        # managed Windows runner may deny its redirected system temp folder.
        self.temp = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / "diagnostics" / "video_planner_failures.jsonl"

    @staticmethod
    def diagnostic(provider="GROQ", category="invalid_request"):
        return {
            "attempts": [
                {
                    "provider": provider,
                    "http_status": 400,
                    "category": category,
                    "provider_code": "bad_request",
                    "provider_message": "Sanitized provider failure.",
                    "request_id": "request-1",
                    "failure_stage": "GROQ_REQUEST",
                    "retryable": False,
                    "fallback_attempted": False,
                    "validation_issues": [{"rule_code": "PROPOSAL_SCHEMA_INVALID", "field": "scenes"}],
                },
                {
                    "provider": "GEMINI",
                    "http_status": 503,
                    "category": "unavailable",
                    "provider_code": "UNAVAILABLE",
                    "provider_message": "Sanitized fallback failure.",
                    "request_id": "request-2",
                    "failure_stage": "GEMINI_REQUEST",
                    "retryable": True,
                    "fallback_attempted": True,
                },
            ],
            "fallback_attempted": True,
        }

    def read_records(self):
        return [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines()]

    def test_records_are_correlated_appended_and_keep_attempt_order(self):
        first = self.diagnostic()
        persist_video_planner_diagnostics("JOB_000101", first, generated_root=self.root)
        second = self.diagnostic(provider="GROQ", category="provider_temporary")
        persist_video_planner_diagnostics("JOB_000102", second, generated_root=self.root)

        records = self.read_records()
        self.assertEqual([record["job_id"] for record in records], ["JOB_000101", "JOB_000102"])
        self.assertEqual(records[0]["planner_diagnostics"], first)
        self.assertEqual(
            list(records[0]["planner_diagnostics"]),
            ["attempts", "fallback_attempted"],
        )
        self.assertEqual(
            list(records[0]["planner_diagnostics"]["attempts"][0]),
            [
                "provider", "http_status", "category", "provider_code", "provider_message",
                "request_id", "failure_stage", "retryable", "fallback_attempted",
                "validation_issues",
            ],
        )
        self.assertEqual(
            [attempt["provider"] for attempt in records[0]["planner_diagnostics"]["attempts"]],
            ["GROQ", "GEMINI"],
        )
        self.assertEqual(records[0]["final_planner_failure_category"], "unavailable")
        self.assertTrue(records[0]["timestamp"].endswith("Z"))

    def test_concurrent_thread_appends_preserve_every_jsonl_record(self):
        errors = []

        def write(index):
            try:
                persist_video_planner_diagnostics(
                    f"JOB_{index:06d}", self.diagnostic(), generated_root=self.root
                )
            except Exception as exc:  # captured for assertion in the owning thread
                errors.append(exc)

        threads = [threading.Thread(target=write, args=(index,)) for index in range(1, 25)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=5)
        self.assertFalse(any(thread.is_alive() for thread in threads))
        self.assertEqual(errors, [])
        records = self.read_records()
        self.assertEqual(len(records), 24)
        self.assertEqual(len({record["job_id"] for record in records}), 24)

    def test_completed_file_is_readable_from_a_new_process(self):
        persist_video_planner_diagnostics("JOB_000103", self.diagnostic(), generated_root=self.root)
        # The writer has closed and fsynced the file. A separate Python process
        # confirms the JSONL is durable and independently readable.
        script = (
            "import json,sys; "
            "rows=[json.loads(x) for x in open(sys.argv[1],encoding='utf-8')]; "
            "print(rows[0]['job_id'], len(rows[0]['planner_diagnostics']['attempts']))"
        )
        result = subprocess.run(
            [sys.executable, "-B", "-c", script, str(self.path)],
            capture_output=True, text=True, timeout=10, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "JOB_000103 2")

    def test_only_allowlisted_fields_are_written(self):
        diagnostic = self.diagnostic()
        diagnostic["api_key"] = "fake-key-not-allowlisted"
        diagnostic["attempts"][0]["prompt"] = "private prompt sentinel"
        diagnostic["attempts"][0]["raw_response"] = "raw response sentinel"
        persist_video_planner_diagnostics("JOB_000104", diagnostic, generated_root=self.root)
        contents = self.path.read_text(encoding="utf-8")
        for forbidden in ("fake-key-not-allowlisted", "private prompt sentinel", "raw response sentinel"):
            self.assertNotIn(forbidden, contents)
        self.assertEqual(set(self.read_records()[0]["planner_diagnostics"]), {"attempts", "fallback_attempted"})

    def test_planner_sanitization_survives_persistence(self):
        secret = "gsk_fake_secret_0123456789abcdef"
        prompt = "private prompt sentinel"
        private_lesson = "private lesson text sentinel"
        raw_response = "raw provider response sentinel"
        error = GroqAPIError(
            400,
            category="invalid_request",
            provider_code="bad_request",
            provider_message=f"{secret} {prompt} {private_lesson}",
            fallback_eligible=False,
        )
        error.raw_response = raw_response
        with patch.object(video_planner, "_planner_prompt", return_value=prompt), patch.object(
            video_planner, "generate_groq_structured_content", side_effect=error
        ), patch.object(video_planner, "generate_gemini_structured_content") as gemini:
            with self.assertRaises(VideoPlanInputError) as raised:
                create_video_plan(
                    {
                        "topic": "private lesson text sentinel", "level": 1,
                        "title": "Private title sentinel", "objective": "Private objective sentinel",
                        "prerequisites": [], "explanation": private_lesson,
                        "concepts": [], "examples": [], "important_points": [],
                        "visual_requirements": [], "assessment_points": [],
                    },
                    student_id="STU_000001",
                    lesson_id="LES_000001",
                )
        gemini.assert_not_called()
        diagnostics = get_video_planner_diagnostics(raised.exception)
        persist_video_planner_diagnostics("JOB_000105", diagnostics, generated_root=self.root)
        contents = self.path.read_text(encoding="utf-8")
        for forbidden in (secret, prompt, private_lesson, raw_response, "api_key"):
            self.assertNotIn(forbidden, contents)
        event = self.read_records()[0]["planner_diagnostics"]["attempts"][0]
        self.assertEqual(event["failure_stage"], "GROQ_REQUEST")
        self.assertLessEqual(len(event["provider_message"]), 500)


if __name__ == "__main__":
    unittest.main()
