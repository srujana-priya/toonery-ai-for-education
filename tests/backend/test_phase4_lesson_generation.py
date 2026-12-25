"""Phase 4 generation tests using isolated persistence and mocked providers."""
from __future__ import annotations

import gc
import asyncio
import json
import os
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from google.genai import errors
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy import event
from sqlalchemy.orm import Session

from backend.ai.gemini_client import (
    GeminiAPIError,
    GeminiConfigurationError,
    GeminiMalformedResponseError,
    GeminiRateLimitError,
    GeminiTimeoutError,
    generate_structured_content,
)
from backend.ai.groq_client import GroqAPIError, GroqConfigurationError, GroqRateLimitError, GroqTimeoutError
from backend.schemas.lesson import GeminiLessonContent


def lesson_content(topic="Binary Search", level=2, difficulty="INTERMEDIATE", name="Binary Search"):
    return {
        "topic": topic,
        "level": level,
        "title": "Understanding Binary Search",
        "objective": "Understand how binary search reduces a sorted search space.",
        "prerequisites": ["Arrays", "Sorted Arrays"],
        "explanation": "Each comparison discards half of the remaining range.",
        "concepts": [{
            "name": name,
            "description": "A search algorithm for sorted data.",
            "difficulty": difficulty,
            "importance": 1.0,
        }],
        "examples": ["Search for 7 in a sorted array."],
        "important_points": ["The input must be sorted."],
        "visual_requirements": [],
        "assessment_points": [],
    }


class PhaseFourLessonGenerationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        # Tests must not load the project-root .env, even when it is present.
        self.dotenv_patcher = patch("backend.config.settings.load_dotenv", return_value=False)
        self.dotenv_patcher.start()
        self.groq_key_patcher = patch.dict(os.environ, {"GROQ_API_KEY": ""})
        self.groq_key_patcher.start()
        self.previous = {
            key: os.environ.get(key)
            for key in ("WH_DATABASE_PATH", "WH_GENERATED_ROOT", "WH_SESSION_SECRET")
        }
        os.environ["WH_DATABASE_PATH"] = str(Path(self.temp_dir.name) / "phase4.db")
        os.environ["WH_GENERATED_ROOT"] = str(Path(self.temp_dir.name) / "generated")
        os.environ["WH_SESSION_SECRET"] = "phase4-test-session-secret"

        from backend.config.settings import get_settings
        from backend.database.database import get_engine, _get_session_factory
        get_settings.cache_clear()
        _get_session_factory.cache_clear()
        if get_engine.cache_info().currsize:
            get_engine().dispose()
        get_engine.cache_clear()

        from backend.main import app
        self.app = app
        self.lifespan = app.router.lifespan_context(app)
        await self.lifespan.__aenter__()
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
            base_url="http://testserver",
        )
        registered = await self.client.post(
            "/auth/register",
            json={"name": "Phase Four Student", "email": "phase4@example.test", "password": "long enough password"},
        )
        self.assertEqual(registered.status_code, 201, registered.text)
        self.student_id = registered.json()["data"]["student_id"]
        login = await self.client.post(
            "/auth/login",
            json={"email": "phase4@example.test", "password": "long enough password"},
        )
        self.assertEqual(login.status_code, 200, login.text)

    async def asyncTearDown(self):
        await self.client.aclose()
        await self.lifespan.__aexit__(None, None, None)
        from backend.config.settings import get_settings
        from backend.database.database import get_engine, _get_session_factory
        _get_session_factory.cache_clear()
        if get_engine.cache_info().currsize:
            get_engine().dispose(close=True)
        get_engine.cache_clear()
        get_settings.cache_clear()
        self.dotenv_patcher.stop()
        self.groq_key_patcher.stop()
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        gc.collect()
        self.temp_dir.cleanup()

    def _counts(self):
        from backend.database.database import get_db_session
        from backend.database.models import Concept, LearningHistory, Lesson, LessonConcept
        db = get_db_session()
        try:
            return tuple(db.query(model).count() for model in (Lesson, Concept, LessonConcept, LearningHistory))
        finally:
            db.close()

    async def test_success_persists_validated_lesson_concepts_history_and_files(self):
        from backend.database.database import get_db_session
        from backend.database.models import Concept, LearningHistory, Lesson, LessonConcept

        before = self._counts()
        with patch("backend.services.lesson_service.generate_lesson_content", return_value=lesson_content()):
            response = await self.client.post(
                "/lessons/generate",
                json={"topic": "Binary Search", "level": 2, "student_input": "Help me understand it", "notes": None},
            )
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()["data"]
        self.assertEqual(set(data), {"lesson_id", "student_id", "topic", "level", "title", "objective", "status"})
        self.assertTrue(data["lesson_id"].startswith("LES_"))
        self.assertEqual(data["student_id"], self.student_id)
        self.assertEqual(data["status"], "GENERATED")
        self.assertEqual(self._counts(), tuple(value + 1 for value in before))

        db = get_db_session()
        try:
            lesson = db.get(Lesson, data["lesson_id"])
            concept = db.query(Concept).one()
            mapping = db.query(LessonConcept).one()
            history = db.query(LearningHistory).one()
            self.assertEqual(lesson.student_id, self.student_id)
            self.assertEqual(lesson.learning_path_id, None)
            self.assertEqual(lesson.status, "GENERATED")
            self.assertEqual(json.loads(lesson.original_input)["student_input"], "Help me understand it")
            self.assertEqual(json.loads(lesson.lesson_json)["concepts"][0]["difficulty"], "INTERMEDIATE")
            self.assertEqual(concept.difficulty, "INTERMEDIATE")
            self.assertEqual(mapping.concept_id, concept.concept_id)
            self.assertEqual(history.event_type, "LESSON_CREATED")
        finally:
            db.close()

        from backend.config.settings import get_settings
        base = Path(get_settings().generated_root) / "students" / self.student_id / "lessons" / data["lesson_id"]
        self.assertTrue((base / "input.json").is_file())
        self.assertTrue((base / "lesson.json").is_file())
        self.assertFalse(any(str(base) in str(value) for value in response.json().values()))

    async def test_groq_primary_persists_one_valid_lesson_and_history_record(self):
        before = self._counts()
        with patch("backend.ai.lesson_generator.get_settings", return_value=SimpleNamespace(groq_api_key="test-only-key")), \
             patch("backend.ai.lesson_generator.generate_groq_structured_content", return_value=lesson_content()) as groq, \
             patch("backend.ai.lesson_generator.generate_structured_content") as gemini:
            response = await self.client.post(
                "/lessons/generate", json={"topic": "Binary Search", "level": 2},
            )
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()["data"]
        self.assertEqual(data["status"], "GENERATED")
        self.assertEqual(self._counts(), tuple(value + 1 for value in before))
        groq.assert_called_once()
        gemini.assert_not_called()
        self.assertEqual(data["student_id"], self.student_id)
        self.assertEqual(data["topic"], "Binary Search")

    async def test_all_learning_levels_and_concept_difficulty_values_are_accepted(self):
        for level, difficulty in ((1, "FOUNDATIONAL"), (2, "INTERMEDIATE"), (3, "ADVANCED")):
            output = lesson_content(topic=f"Topic {level}", level=level, difficulty=difficulty, name=f"Concept {level}")
            with patch("backend.services.lesson_service.generate_lesson_content", return_value=output):
                response = await self.client.post(
                    "/lessons/generate", json={"topic": f"Topic {level}", "level": level},
                )
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["data"]["level"], level)
        self.assertEqual(self._counts()[:3], (67, 3, 3))  # 64 shared curriculum lessons + 3 generated lessons.

    async def test_missing_and_invalid_concept_difficulty_fail_without_partial_persistence(self):
        for invalid in ("missing", "NOT_A_DIFFICULTY", "unexpected-field"):
            output = lesson_content()
            if invalid == "missing":
                del output["concepts"][0]["difficulty"]
            elif invalid == "NOT_A_DIFFICULTY":
                output["concepts"][0]["difficulty"] = invalid
            else:
                output["unexpected"] = "not in the frozen contract"
            before = self._counts()
            with patch("backend.services.lesson_service.generate_lesson_content", return_value=output):
                response = await self.client.post("/lessons/generate", json={"topic": "Binary Search", "level": 2})
            self.assertEqual(response.status_code, 422, response.text)
            self.assertEqual(response.json()["error"]["code"], "VALIDATION_FAILED")
            self.assertEqual(self._counts(), before)
        generated_root = Path(os.environ["WH_GENERATED_ROOT"])
        self.assertFalse(list(generated_root.rglob("lesson.json")))

    async def test_all_four_lesson_arrays_accept_empty_and_json_compatible_values(self):
        from backend.database.database import get_db_session
        from backend.database.models import Lesson

        arrays = ("examples", "important_points", "visual_requirements", "assessment_points")
        empty = lesson_content(topic="Empty arrays")
        for field in arrays:
            empty[field] = []
        with patch("backend.services.lesson_service.generate_lesson_content", return_value=empty):
            response = await self.client.post("/lessons/generate", json={"topic": "Empty arrays", "level": 2})
        self.assertEqual(response.status_code, 200, response.text)
        lesson_id = response.json()["data"]["lesson_id"]
        db = get_db_session()
        try:
            stored = db.get(Lesson, lesson_id)
            stored_arrays = json.loads(stored.lesson_json)
            for field in arrays:
                self.assertEqual(stored_arrays[field], [])
        finally:
            db.close()

        opaque = lesson_content(topic="Opaque arrays")
        opaque["examples"] = [{"text": "case", "steps": [1, {"keep": True}]}]
        opaque["important_points"] = [None, 7, {"fact": ["x", False]}]
        opaque["visual_requirements"] = [{"description": "illustrative only", "details": [1, 2]}]
        opaque["assessment_points"] = [["checkpoint"], {"topic": "sorting", "weight": 0.5}]
        with patch("backend.services.lesson_service.generate_lesson_content", return_value=opaque):
            response = await self.client.post("/lessons/generate", json={"topic": "Opaque arrays", "level": 2})
        self.assertEqual(response.status_code, 200, response.text)
        lesson_id = response.json()["data"]["lesson_id"]
        response = await self.client.get(f"/lessons/{lesson_id}")
        self.assertEqual(response.status_code, 200, response.text)
        stored = response.json()["data"]["lesson"]["lesson_json"]
        for field in arrays:
            self.assertEqual(stored[field], opaque[field])

    async def test_missing_required_lesson_array_is_rejected_without_persistence(self):
        for field in ("examples", "important_points", "visual_requirements", "assessment_points"):
            output = lesson_content()
            del output[field]
            before = self._counts()
            with patch("backend.services.lesson_service.generate_lesson_content", return_value=output):
                response = await self.client.post("/lessons/generate", json={"topic": "Binary Search", "level": 2})
            self.assertEqual(response.status_code, 422, response.text)
            self.assertEqual(response.json()["error"]["code"], "VALIDATION_FAILED")
            self.assertEqual(self._counts(), before)

    async def test_existing_normalized_concept_is_reused_without_overwriting_fields(self):
        from backend.database.database import get_db_session
        from backend.database.models import Concept, LessonConcept
        from backend.utils.ids import generate_concept_id

        db = get_db_session()
        try:
            existing = Concept(
                concept_id=generate_concept_id(), name="Binary Search", description="Stored description",
                difficulty="FOUNDATIONAL", created_at=datetime.now(timezone.utc), updated_at=datetime.now(timezone.utc),
            )
            db.add(existing)
            db.commit()
            existing_id = existing.concept_id
        finally:
            db.close()

        output = lesson_content(difficulty="ADVANCED", name="  binary   search  ")
        with patch("backend.services.lesson_service.generate_lesson_content", return_value=output):
            response = await self.client.post("/lessons/generate", json={"topic": "Binary Search", "level": 2})
        self.assertEqual(response.status_code, 200, response.text)
        db = get_db_session()
        try:
            self.assertEqual(db.query(Concept).count(), 1)
            stored = db.get(Concept, existing_id)
            self.assertEqual(stored.description, "Stored description")
            self.assertEqual(stored.difficulty, "FOUNDATIONAL")
            self.assertEqual(db.query(LessonConcept).one().concept_id, existing_id)
        finally:
            db.close()

    async def test_missing_configuration_and_provider_errors_use_documented_envelope(self):
        from backend.ai.gemini_client import GeminiConfigurationError

        cases = (
            (GeminiConfigurationError(), "AI_GENERATION_FAILED"),
            (GeminiTimeoutError(), "AI_GENERATION_FAILED"),
            (GeminiRateLimitError(), "AI_GENERATION_FAILED"),
            (GeminiAPIError(), "AI_GENERATION_FAILED"),
            (GroqConfigurationError(), "AI_GENERATION_FAILED"),
            (GroqTimeoutError(category="read_timeout"), "AI_GENERATION_FAILED"),
            (GroqRateLimitError(category="rate_limit"), "AI_GENERATION_FAILED"),
            (GroqAPIError(401), "AI_GENERATION_FAILED"),
        )
        for exception, expected_code in cases:
            with patch("backend.services.lesson_service.generate_lesson_content", side_effect=exception):
                response = await self.client.post("/lessons/generate", json={"topic": "Binary Search", "level": 2})
            self.assertEqual(response.status_code, 500, response.text)
            self.assertEqual(response.json()["error"]["code"], expected_code)
            self.assertNotIn("traceback", response.text.lower())

    async def test_missing_api_key_is_detected_without_disclosing_it(self):
        from backend.config.settings import get_settings

        provider_slots = {
            "GROQ_API_KEY": "",
            "GROQ_API_KEY_2": "",
            "GROQ_API_KEY_3": "",
            "GROQ_API_KEY_4": "",
            "GROQ_API_KEY_5": "",
            "GEMINI_API_KEY": "",
            "GEMINI_API_KEY_2": "",
            "GEMINI_API_KEY_3": "",
        }
        with patch.dict(os.environ, provider_slots), patch(
            "backend.ai.gemini_client.require_gemini_api_key", side_effect=RuntimeError("missing")
        ), patch("backend.ai.groq_client.httpx.post") as groq_request, patch(
            "backend.ai.gemini_client._new_client"
        ) as gemini_client:
            # Settings are cached, so refresh after isolating every configured
            # slot; never consult the real environment or project .env here.
            get_settings.cache_clear()
            try:
                response = await self.client.post(
                    "/lessons/generate", json={"topic": "Binary Search", "level": 2}
                )
            finally:
                get_settings.cache_clear()
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["error"]["code"], "AI_GENERATION_FAILED")
        self.assertNotIn("GEMINI_API_KEY", response.text)
        groq_request.assert_not_called()
        gemini_client.assert_not_called()

    async def test_gemini_boundary_uses_structured_json_and_maps_timeout_and_bad_json(self):
        class FakeModels:
            def __init__(self, text=None, error=None):
                self.text = text
                self.error = error
                self.kwargs = None

            def generate_content(self, **kwargs):
                self.kwargs = kwargs
                if self.error:
                    raise self.error
                return SimpleNamespace(text=self.text)

        class FakeClient:
            def __init__(self, models):
                self.models = models
                self.closed = False

            def close(self):
                self.closed = True

        valid = lesson_content()
        models = FakeModels(json.dumps(valid))
        client = FakeClient(models)
        with patch("backend.ai.gemini_client.require_gemini_api_key", return_value="test-only-key"), \
             patch("backend.ai.gemini_client.get_settings", return_value=SimpleNamespace(gemini_model="gemini-2.5-flash")), \
             patch("backend.ai.gemini_client._new_client", return_value=client):
            result = generate_structured_content("lesson prompt", GeminiLessonContent)
        self.assertEqual(result["topic"], "Binary Search")
        self.assertEqual(models.kwargs["config"].response_mime_type, "application/json")
        self.assertIsNone(models.kwargs["config"].response_schema)
        self.assertEqual(
            models.kwargs["config"].response_json_schema,
            GeminiLessonContent.model_json_schema(),
        )
        self.assertTrue(client.closed)

        timeout_client = FakeClient(FakeModels(error=httpx.TimeoutException("timeout")))
        with patch("backend.ai.gemini_client.require_gemini_api_key", return_value="test-only-key"), \
             patch("backend.ai.gemini_client.get_settings", return_value=SimpleNamespace(gemini_model="gemini-2.5-flash")), \
             patch("backend.ai.gemini_client._new_client", return_value=timeout_client):
            with self.assertRaises(GeminiTimeoutError):
                generate_structured_content("prompt", GeminiLessonContent)
        self.assertTrue(timeout_client.closed)

        bad_json_client = FakeClient(FakeModels("not-json"))
        with patch("backend.ai.gemini_client.require_gemini_api_key", return_value="test-only-key"), \
             patch("backend.ai.gemini_client.get_settings", return_value=SimpleNamespace(gemini_model="gemini-2.5-flash")), \
             patch("backend.ai.gemini_client._new_client", return_value=bad_json_client):
            with self.assertRaises(GeminiMalformedResponseError):
                generate_structured_content("prompt", GeminiLessonContent)

        rate_limited_client = FakeClient(FakeModels(error=errors.APIError(429, {"error": {"message": "ignored"}})))
        with patch("backend.ai.gemini_client.require_gemini_api_key", return_value="test-only-key"), \
             patch("backend.ai.gemini_client.get_settings", return_value=SimpleNamespace(gemini_model="gemini-2.5-flash")), \
             patch("backend.ai.gemini_client._new_client", return_value=rate_limited_client):
            with self.assertRaises(GeminiRateLimitError):
                generate_structured_content("prompt", GeminiLessonContent)
        self.assertTrue(rate_limited_client.closed)

        provider_error_client = FakeClient(FakeModels(error=errors.APIError(503, {"error": {"message": "ignored"}})))
        with patch("backend.ai.gemini_client.require_gemini_api_key", return_value="test-only-key"), \
             patch("backend.ai.gemini_client.get_settings", return_value=SimpleNamespace(gemini_model="gemini-2.5-flash")), \
             patch("backend.ai.gemini_client._new_client", return_value=provider_error_client):
            with self.assertRaises(GeminiAPIError):
                generate_structured_content("prompt", GeminiLessonContent)

    async def test_invalid_request_and_unauthenticated_request_are_rejected(self):
        unauthenticated = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app, raise_app_exceptions=False), base_url="http://testserver",
        )
        try:
            response = await unauthenticated.post("/lessons/generate", json={"topic": "Binary Search", "level": 2})
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.json()["error"]["code"], "UNAUTHORIZED")
        finally:
            await unauthenticated.aclose()

        for request in (
            {"topic": "   ", "level": 1},
            {"topic": "Binary Search", "level": 4},
            {"topic": "Binary Search", "level": 2, "student_id": "STU_999999"},
        ):
            response = await self.client.post("/lessons/generate", json=request)
            self.assertEqual(response.status_code, 400, response.text)
            self.assertEqual(response.json()["error"]["code"], "INVALID_INPUT")

    async def test_database_failure_rolls_back_all_records_and_staged_files(self):
        before = self._counts()
        with patch("backend.services.lesson_service.generate_lesson_content", return_value=lesson_content()), \
             patch("backend.services.lesson_service.repositories.create_lesson_concept", side_effect=SQLAlchemyError("forced")):
            response = await self.client.post("/lessons/generate", json={"topic": "Binary Search", "level": 2})
        self.assertEqual(response.status_code, 500, response.text)
        self.assertEqual(response.json()["error"]["code"], "DATABASE_ERROR")
        self.assertEqual(self._counts(), before)
        self.assertFalse(list(Path(os.environ["WH_GENERATED_ROOT"]).rglob("lesson.json")))

    async def test_each_database_persistence_stage_failure_rolls_back(self):
        generated_root = Path(os.environ["WH_GENERATED_ROOT"])
        for method_name in ("create_concept", "create_lesson", "create_lesson_concept", "create_history_event"):
            before = self._counts()
            with patch("backend.services.lesson_service.generate_lesson_content", return_value=lesson_content()), \
                 patch(f"backend.services.lesson_service.repositories.{method_name}", side_effect=SQLAlchemyError("forced stage failure")):
                response = await self.client.post("/lessons/generate", json={"topic": "Binary Search", "level": 2})
            self.assertEqual(response.status_code, 500, method_name)
            self.assertEqual(response.json()["error"]["code"], "DATABASE_ERROR", method_name)
            self.assertEqual(self._counts(), before, method_name)
            self.assertFalse(list(generated_root.rglob("lesson.json")), method_name)
            self.assertFalse(list(generated_root.rglob(".LES_*")), method_name)

    async def test_database_commit_failure_rolls_back_rows_and_published_files(self):
        from backend.database.database import get_engine

        before = self._counts()
        def fail_before_commit(session):
            if session.get_bind() is get_engine():
                raise SQLAlchemyError("injected commit failure")

        event.listen(Session, "before_commit", fail_before_commit)
        try:
            with patch("backend.services.lesson_service.generate_lesson_content", return_value=lesson_content()):
                response = await self.client.post("/lessons/generate", json={"topic": "Binary Search", "level": 2})
        finally:
            event.remove(Session, "before_commit", fail_before_commit)
        self.assertEqual(response.status_code, 500, response.text)
        self.assertEqual(response.json()["error"]["code"], "DATABASE_ERROR")
        self.assertEqual(self._counts(), before)
        self.assertFalse(list(Path(os.environ["WH_GENERATED_ROOT"]).rglob("lesson.json")))

    async def test_persistence_failure_after_groq_primary_does_not_repeat_provider_request(self):
        from backend.database.database import get_engine

        before = self._counts()

        def fail_before_commit(session):
            if session.get_bind() is get_engine():
                raise SQLAlchemyError("injected commit failure")

        event.listen(Session, "before_commit", fail_before_commit)
        try:
            with patch("backend.ai.lesson_generator.get_settings", return_value=SimpleNamespace(groq_api_key="test-only-key")), \
                 patch("backend.ai.lesson_generator.generate_groq_structured_content", return_value=lesson_content()) as groq, \
                 patch("backend.ai.lesson_generator.generate_structured_content") as gemini:
                response = await self.client.post(
                    "/lessons/generate", json={"topic": "Binary Search", "level": 2},
                )
        finally:
            event.remove(Session, "before_commit", fail_before_commit)
        self.assertEqual(response.status_code, 500, response.text)
        self.assertEqual(response.json()["error"]["code"], "DATABASE_ERROR")
        self.assertEqual(self._counts(), before)
        groq.assert_called_once()
        gemini.assert_not_called()

    async def test_post_commit_exception_preserves_committed_lesson_files(self):
        from backend.database.database import get_db_session
        from backend.database.models import Lesson

        def fail_after_commit(_session):
            raise RuntimeError("injected after-commit failure")

        event.listen(Session, "after_commit", fail_after_commit)
        try:
            with patch("backend.services.lesson_service.generate_lesson_content", return_value=lesson_content()):
                response = await self.client.post("/lessons/generate", json={"topic": "Binary Search", "level": 2})
        finally:
            event.remove(Session, "after_commit", fail_after_commit)
        self.assertEqual(response.status_code, 200, response.text)
        lesson_id = response.json()["data"]["lesson_id"]
        base = Path(os.environ["WH_GENERATED_ROOT"]) / "students" / self.student_id / "lessons" / lesson_id
        self.assertTrue((base / "lesson.json").is_file())
        db = get_db_session()
        try:
            self.assertIsNotNone(db.get(Lesson, lesson_id))
        finally:
            db.close()

    async def test_filesystem_write_and_rename_failures_clean_only_staged_lesson(self):
        from backend.database.database import get_db_session
        from backend.database.models import Lesson
        from backend.utils.json_utils import write_json as real_write_json

        generated_root = Path(os.environ["WH_GENERATED_ROOT"])
        unrelated = generated_root / "students" / self.student_id / "lessons" / "LES_999999" / "unrelated.txt"
        unrelated.parent.mkdir(parents=True, exist_ok=True)
        unrelated.write_text("preserve", encoding="utf-8")
        before = self._counts()

        def fail_lesson_write(path, value):
            real_write_json(path, value)
            if Path(path).name == "lesson.json":
                raise OSError("injected write failure")

        with patch("backend.services.lesson_service.generate_lesson_content", return_value=lesson_content()), \
             patch("backend.services.lesson_service.write_json", side_effect=fail_lesson_write):
            write_response = await self.client.post("/lessons/generate", json={"topic": "Binary Search", "level": 2})
        self.assertEqual(write_response.status_code, 500)
        self.assertEqual(self._counts(), before)
        self.assertFalse(list(generated_root.rglob(".LES_*")))
        self.assertEqual(unrelated.read_text(encoding="utf-8"), "preserve")

        with patch("backend.services.lesson_service.generate_lesson_content", return_value=lesson_content()), \
             patch("backend.services.lesson_service.os.replace", side_effect=OSError("injected rename failure")):
            rename_response = await self.client.post("/lessons/generate", json={"topic": "Binary Search", "level": 2})
        self.assertEqual(rename_response.status_code, 500)
        self.assertEqual(self._counts(), before)
        self.assertFalse(list(generated_root.rglob(".LES_*")))
        self.assertEqual(unrelated.read_text(encoding="utf-8"), "preserve")

    async def test_cleanup_failure_is_reported_without_deleting_unrelated_assets(self):
        from backend.utils.json_utils import write_json as real_write_json

        generated_root = Path(os.environ["WH_GENERATED_ROOT"])
        stage_paths = []

        def fail_after_write(path, value):
            real_write_json(path, value)
            if Path(path).name == "lesson.json":
                raise OSError("injected write failure")

        def fail_cleanup(path):
            stage_paths.append(Path(path))
            raise OSError("injected cleanup failure")

        with patch("backend.services.lesson_service.generate_lesson_content", return_value=lesson_content()), \
             patch("backend.services.lesson_service.write_json", side_effect=fail_after_write), \
             patch("backend.services.lesson_service.shutil.rmtree", side_effect=fail_cleanup):
            response = await self.client.post("/lessons/generate", json={"topic": "Binary Search", "level": 2})
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["error"]["code"], "DATABASE_ERROR")
        self.assertEqual(len(stage_paths), 1)
        self.assertTrue(stage_paths[0].exists())
        self.assertTrue((stage_paths[0] / "lesson.json").is_file())

    async def test_cleanup_failure_is_secondary_to_original_persistence_failure(self):
        from backend.database.database import get_db_session
        from backend.services.lesson_service import LessonPersistenceError, create_lesson

        persistence_error = OSError("original write failure")
        cleanup_error = OSError("secondary cleanup failure")
        db = get_db_session()
        try:
            with patch("backend.services.lesson_service.generate_lesson_content", return_value=lesson_content()), \
                 patch("backend.services.lesson_service.write_json", side_effect=persistence_error), \
                 patch("backend.services.lesson_service._cleanup", side_effect=cleanup_error):
                with self.assertRaises(LessonPersistenceError) as raised:
                    create_lesson(db, self.student_id, "Binary Search", 2, None, None)
        finally:
            db.close()

        error = raised.exception
        self.assertIs(error.__cause__, persistence_error)
        self.assertEqual(error.cleanup_errors, (cleanup_error,))
        self.assertNotIn(str(persistence_error), str(error))
        self.assertNotIn(str(cleanup_error), str(error))

    async def test_unknown_commit_probe_preserves_published_lesson_and_safe_error(self):
        from backend.services import lesson_service

        real_persist = lesson_service._persist_lesson_transaction

        def commit_then_report_ambiguous(*args, **kwargs):
            real_persist(*args, **kwargs)
            raise SQLAlchemyError("commit outcome unavailable")

        with patch("backend.services.lesson_service.generate_lesson_content", return_value=lesson_content()), \
             patch("backend.services.lesson_service._persist_lesson_transaction", side_effect=commit_then_report_ambiguous), \
             patch("backend.services.lesson_service._committed_lesson_after_error", return_value=None) as probe:
            response = await self.client.post("/lessons/generate", json={"topic": "Binary Search", "level": 2})

        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["error"]["code"], "DATABASE_ERROR")
        self.assertEqual(response.json()["error"]["message"], "The lesson could not be saved.")
        self.assertNotIn("commit outcome unavailable", response.text)
        self.assertNotIn("committed", response.text.lower())
        self.assertNotIn("rolled back", response.text.lower())
        probe.assert_called_once()

        published_root = Path(os.environ["WH_GENERATED_ROOT"]) / "students" / self.student_id / "lessons"
        published = list(published_root.glob("LES_*"))
        self.assertEqual(len(published), 1)
        self.assertTrue((published[0] / "lesson.json").is_file())
        self.assertFalse(list(published_root.glob(".LES_*")))

    async def test_concurrent_normalized_concept_creation_reuses_one_canonical_row(self):
        from backend.database.database import get_db_session
        from backend.database.models import Concept, LessonConcept
        from backend.database import repositories

        original_lookup = repositories.get_concept_by_name
        barrier = threading.Barrier(2, timeout=10)
        lookup_lock = threading.Lock()
        missing_lookup_count = 0

        def synchronized_lookup(db, normalized_name):
            nonlocal missing_lookup_count
            result = original_lookup(db, normalized_name)
            if normalized_name == "shared concept" and result is None:
                with lookup_lock:
                    should_wait = missing_lookup_count < 2
                    missing_lookup_count += 1
                if should_wait:
                    barrier.wait()
            return result

        def generated(_student_id, topic, level, _student_input, _notes):
            return lesson_content(topic=topic, level=level, difficulty="ADVANCED", name=" Shared   Concept ")

        with patch("backend.services.lesson_service.repositories.get_concept_by_name", side_effect=synchronized_lookup), \
             patch("backend.services.lesson_service.generate_lesson_content", side_effect=generated):
            responses = await asyncio.gather(
                self.client.post("/lessons/generate", json={"topic": "Concurrent A", "level": 2}),
                self.client.post("/lessons/generate", json={"topic": "Concurrent B", "level": 2}),
            )
        self.assertTrue(all(response.status_code == 200 for response in responses), [r.text for r in responses])
        db = get_db_session()
        try:
            concepts = db.query(Concept).filter(Concept.name == "shared concept").all()
            self.assertEqual(len(concepts), 1)
            self.assertEqual(concepts[0].difficulty, "ADVANCED")
            self.assertEqual(db.query(LessonConcept).filter_by(concept_id=concepts[0].concept_id).count(), 2)
        finally:
            db.close()

    async def test_student_ownership_and_global_curriculum_records_are_preserved(self):
        from backend.database.database import get_db_session
        from backend.database.models import Course, LearningPath, LearningPathItem, Lesson

        db = get_db_session()
        try:
            course = db.query(Course).one()
            path = db.query(LearningPath).filter_by(course_id=course.course_id).one()
            item = db.query(LearningPathItem).filter_by(learning_path_id=path.learning_path_id, sequence_number=1).one()
            global_lesson = db.get(Lesson, item.lesson_id)
            before = (global_lesson.title, global_lesson.student_id, global_lesson.level, global_lesson.lesson_json, db.query(Lesson).count())
            global_lesson_id = global_lesson.lesson_id
        finally:
            db.close()

        with patch("backend.services.lesson_service.generate_lesson_content", return_value=lesson_content()):
            generated = await self.client.post("/lessons/generate", json={"topic": "Binary Search", "level": 2})
        self.assertEqual(generated.status_code, 200, generated.text)
        private_id = generated.json()["data"]["lesson_id"]

        second = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app, raise_app_exceptions=False), base_url="http://testserver",
        )
        try:
            registered = await second.post(
                "/auth/register", json={"name": "Other Student", "email": "other@example.test", "password": "long enough password"},
            )
            self.assertEqual(registered.status_code, 201)
            logged_in = await second.post(
                "/auth/login", json={"email": "other@example.test", "password": "long enough password"},
            )
            self.assertEqual(logged_in.status_code, 200)
            forbidden = await second.get(f"/lessons/{private_id}")
            self.assertEqual(forbidden.status_code, 403)
            self.assertEqual(forbidden.json()["error"]["code"], "FORBIDDEN")
            shared = await second.get(f"/lessons/{global_lesson_id}")
            self.assertEqual(shared.status_code, 200)
            self.assertIsNone(shared.json()["data"]["lesson"]["student_id"])
        finally:
            await second.aclose()

        db = get_db_session()
        try:
            global_lesson = db.get(Lesson, global_lesson_id)
            after = (global_lesson.title, global_lesson.student_id, global_lesson.level, global_lesson.lesson_json, db.query(Lesson).count() - 1)
            self.assertEqual(before, after)
        finally:
            db.close()


if __name__ == "__main__":
    unittest.main()
