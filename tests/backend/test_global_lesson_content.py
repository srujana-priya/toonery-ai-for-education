"""Tests for curated global curriculum lesson resolution."""
from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.database.models import Base, Lesson
from backend.services import curriculum_service


def valid_content(topic="Introduction to Data Structures", level=1):
    return {
        "topic": topic,
        "level": level,
        "title": topic,
        "objective": "Explain the topic.",
        "prerequisites": [],
        "explanation": "A concise explanation.",
        "concepts": [{
            "name": "Data Structure",
            "description": "A way to organize data.",
            "difficulty": "FOUNDATIONAL",
            "importance": 1.0,
        }],
        "examples": [],
        "important_points": [{"text": "JSON-compatible opaque item"}],
        "visual_requirements": [],
        "assessment_points": [],
    }


def entry(level=1, content=None):
    return {
        "lesson_id": "LES_000001",
        "level": level,
        "content_version": "test-content-v1",
        "lesson_content": valid_content(level=level) if content is None else content,
    }


class GlobalLessonContentResolverTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.source_path = Path(self.temp_dir.name) / "global_lesson_content.json"
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        now = datetime.now(timezone.utc)
        self.db.add(Lesson(
            lesson_id="LES_000001",
            learning_path_id=None,
            student_id=None,
            topic="Introduction to Data Structures",
            level=None,
            title="Introduction to Data Structures",
            objective=None,
            original_input=None,
            notes=None,
            lesson_json=None,
            status=None,
            created_at=now,
            updated_at=now,
        ))
        self.db.commit()
        self.path_patcher = patch.object(
            curriculum_service, "GLOBAL_LESSON_CONTENT_PATH", self.source_path
        )
        self.path_patcher.start()

    def tearDown(self):
        self.path_patcher.stop()
        self.db.close()
        self.engine.dispose()
        self.temp_dir.cleanup()

    def write_source(self, entries):
        self.source_path.write_text(json.dumps({"entries": entries}), encoding="utf-8")

    def test_resolves_content_and_deterministic_version_identity(self):
        self.write_source([entry()])

        content, version = curriculum_service.resolve_global_lesson_content(
            self.db, "LES_000001", 1
        )

        self.assertEqual(content, valid_content())
        self.assertEqual(version, "test-content-v1")

    def test_missing_lesson_level_entry_fails_clearly(self):
        self.write_source([entry()])

        with self.assertRaises(curriculum_service.GlobalLessonContentError) as raised:
            curriculum_service.resolve_global_lesson_content(self.db, "LES_000001", 2)

        self.assertEqual(raised.exception.code, "VIDEO_INPUT_UNAVAILABLE")

    def test_invalid_level_fails_as_invalid_input(self):
        self.write_source([entry()])

        for level in (0, 4, True, "1"):
            with self.subTest(level=level):
                with self.assertRaises(curriculum_service.GlobalLessonContentError) as raised:
                    curriculum_service.resolve_global_lesson_content(self.db, "LES_000001", level)
                self.assertEqual(raised.exception.code, "INVALID_INPUT")

    def test_malformed_json_fails_without_exposing_parser_details(self):
        self.source_path.write_text('{"entries": [', encoding="utf-8")

        with self.assertRaises(curriculum_service.GlobalLessonContentError) as raised:
            curriculum_service.resolve_global_lesson_content(self.db, "LES_000001", 1)

        self.assertEqual(raised.exception.code, "VIDEO_INPUT_UNAVAILABLE")
        self.assertNotIn("line", str(raised.exception).lower())

    def test_duplicate_json_keys_and_duplicate_lesson_level_entries_are_rejected(self):
        self.source_path.write_text(
            '{"entries": [], "entries": []}', encoding="utf-8"
        )
        with self.assertRaises(curriculum_service.GlobalLessonContentError):
            curriculum_service.resolve_global_lesson_content(self.db, "LES_000001", 1)

        self.write_source([entry(), entry()])
        with self.assertRaises(curriculum_service.GlobalLessonContentError) as raised:
            curriculum_service.resolve_global_lesson_content(self.db, "LES_000001", 1)
        self.assertEqual(raised.exception.code, "VIDEO_INPUT_UNAVAILABLE")

    def test_invalid_content_and_curriculum_mismatch_are_rejected(self):
        invalid = valid_content()
        invalid["concepts"][0]["difficulty"] = "BEGINNER"
        self.write_source([entry(content=invalid)])
        with self.assertRaises(curriculum_service.GlobalLessonContentError):
            curriculum_service.resolve_global_lesson_content(self.db, "LES_000001", 1)

        self.write_source([entry(content=valid_content(topic="Arrays"))])
        with self.assertRaises(curriculum_service.GlobalLessonContentError):
            curriculum_service.resolve_global_lesson_content(self.db, "LES_000001", 1)

    def test_student_owned_lesson_is_not_accepted_as_global_content_source(self):
        lesson = self.db.get(Lesson, "LES_000001")
        lesson.student_id = "STU_000001"
        self.db.commit()
        self.write_source([entry()])

        with self.assertRaises(curriculum_service.GlobalLessonContentError) as raised:
            curriculum_service.resolve_global_lesson_content(self.db, "LES_000001", 1)
        self.assertEqual(raised.exception.code, "VIDEO_INPUT_UNAVAILABLE")


if __name__ == "__main__":
    unittest.main()
