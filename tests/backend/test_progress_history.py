"""Progress/history API tests against isolated SQLite and real session auth."""
import gc
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import httpx


class ProgressHistoryAPITests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.settings_patcher = patch("backend.config.settings.load_dotenv", return_value=False)
        self.settings_patcher.start()
        self.previous = {key: os.environ.get(key) for key in (
            "WH_DATABASE_PATH", "WH_GENERATED_ROOT", "WH_SESSION_SECRET",
        )}
        os.environ["WH_DATABASE_PATH"] = str(Path(self.temp_dir.name) / "progress-history.sqlite")
        os.environ["WH_GENERATED_ROOT"] = str(Path(self.temp_dir.name) / "generated")
        os.environ["WH_SESSION_SECRET"] = "progress-history-test-session-secret"
        from backend.config.settings import get_settings
        from backend.database.database import get_engine, _get_session_factory
        get_settings.cache_clear()
        _get_session_factory.cache_clear()
        if get_engine.cache_info().currsize:
            get_engine().dispose(close=True)
        get_engine.cache_clear()
        from backend.main import create_app
        self.app = create_app()
        self.lifespan = self.app.router.lifespan_context(self.app)
        await self.lifespan.__aenter__()
        transport = httpx.ASGITransport(app=self.app, raise_app_exceptions=False)
        self.client = httpx.AsyncClient(transport=transport, base_url="http://testserver")
        self.other_client = httpx.AsyncClient(transport=transport, base_url="http://testserver")
        self.student_id = await self._register(self.client, "progress-one@example.test")
        self.other_student_id = await self._register(self.other_client, "progress-two@example.test")
        self.lesson_id = self._seed_private_lesson(self.student_id)
        self.other_lesson_id = self._seed_private_lesson(self.other_student_id)

    async def asyncTearDown(self):
        await self.client.aclose()
        await self.other_client.aclose()
        await self.lifespan.__aexit__(None, None, None)
        from backend.config.settings import get_settings
        from backend.database.database import get_engine, _get_session_factory
        _get_session_factory.cache_clear()
        if get_engine.cache_info().currsize:
            get_engine().dispose(close=True)
        get_engine.cache_clear()
        get_settings.cache_clear()
        self.settings_patcher.stop()
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        gc.collect()
        self.temp_dir.cleanup()

    async def _register(self, client, email):
        response = await client.post("/auth/register", json={
            "name": "Progress Learner", "email": email, "password": "safe test password",
        })
        self.assertEqual(response.status_code, 201, response.text)
        student_id = response.json()["data"]["student_id"]
        logged_in = await client.post("/auth/login", json={"email": email, "password": "safe test password"})
        self.assertEqual(logged_in.status_code, 200, logged_in.text)
        return student_id

    def _seed_private_lesson(self, student_id):
        from backend.database.database import get_db_session
        from backend.database.models import Lesson
        from backend.utils.ids import generate_lesson_id
        now = datetime.now(timezone.utc)
        db = get_db_session()
        try:
            lesson_id = generate_lesson_id()
            db.add(Lesson(
                lesson_id=lesson_id, learning_path_id=None, student_id=student_id,
                topic="Stacks", level=1, title="Stack basics", objective="Understand a stack.",
                original_input="{}", notes=None, lesson_json="{}", status="GENERATED",
                created_at=now, updated_at=now,
            ))
            db.commit()
            return lesson_id
        finally:
            db.close()

    def _seed_learning_records(self, *, assessment_status="COMPLETED", attempt_status="COMPLETED", event_type="ASSESSMENT_ATTEMPT_COMPLETED", score=4.0):
        from backend.database.database import get_db_session
        from backend.database.models import Assessment, AssessmentAttempt, LearningHistory
        from backend.utils.ids import generate_assessment_id, generate_attempt_id, generate_history_id
        now = datetime.now(timezone.utc)
        db = get_db_session()
        try:
            assessment_id = generate_assessment_id()
            attempt_id = generate_attempt_id()
            db.add(Assessment(
                assessment_id=assessment_id, lesson_id=self.lesson_id, student_id=self.student_id,
                title="Stack check", instructions="Answer five questions.", total_questions=5,
                status=assessment_status, created_at=now - timedelta(minutes=2), updated_at=now,
            ))
            db.add(AssessmentAttempt(
                attempt_id=attempt_id, assessment_id=assessment_id, student_id=self.student_id,
                attempt_number=1, score=score if attempt_status == "COMPLETED" else None,
                percentage=80.0 if attempt_status == "COMPLETED" else None,
                status=attempt_status, started_at=now - timedelta(minutes=1),
                completed_at=now if attempt_status == "COMPLETED" else None,
            ))
            if event_type:
                db.add(LearningHistory(
                    history_id=generate_history_id(), student_id=self.student_id,
                    event_type=event_type, entity_type="ASSESSMENT_ATTEMPT", entity_id=attempt_id,
                    metadata_json=(f'{{"assessment_id":"{assessment_id}","attempt_number":1,"score":{score},"percentage":80.0}}' if attempt_status == "COMPLETED" else f'{{"assessment_id":"{assessment_id}","attempt_number":1}}'),
                    created_at=now if attempt_status == "COMPLETED" else now - timedelta(minutes=1),
                ))
            db.commit()
            return assessment_id, attempt_id
        finally:
            db.close()

    def _seed_history(self, count, *, student_id=None):
        from backend.database.database import get_db_session
        from backend.database.models import LearningHistory
        from backend.utils.ids import generate_history_id
        db = get_db_session()
        now = datetime.now(timezone.utc)
        try:
            for index in range(count):
                db.add(LearningHistory(
                    history_id=generate_history_id(), student_id=student_id or self.student_id,
                    event_type="LESSON_CREATED", entity_type="LESSON", entity_id=self.lesson_id,
                    metadata_json=f'{{"topic":"Stacks","sequence":{index}}}',
                    created_at=now + timedelta(seconds=index),
                ))
            db.commit()
        finally:
            db.close()

    async def test_progress_without_activity_is_empty_and_student_scoped(self):
        response = await self.client.get(f"/students/{self.student_id}/progress")
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()["data"]
        self.assertEqual(data["completed_lessons"], 0)
        self.assertGreater(data["available_lessons"], 0)
        self.assertEqual(data["completion_percent"], 0.0)
        self.assertEqual(data["available_assessments"], 0)
        self.assertEqual(data["completed_videos"], 0)

    async def test_completed_assessment_is_authoritative_progress_and_history_outcome(self):
        self._seed_learning_records()
        progress = await self.client.get(f"/students/{self.student_id}/lessons/{self.lesson_id}/progress")
        self.assertEqual(progress.status_code, 200, progress.text)
        self.assertEqual(progress.json()["data"]["status"], "COMPLETED")
        self.assertTrue(progress.json()["data"]["assessment_completed"])
        self.assertEqual(progress.json()["data"]["progress_percent"], 100.0)
        summary = (await self.client.get(f"/students/{self.student_id}/progress")).json()["data"]
        self.assertEqual(summary["completed_lessons"], 1)
        self.assertEqual(summary["completed_assessments"], 1)
        history = (await self.client.get(f"/students/{self.student_id}/history")).json()["data"]["events"]
        self.assertEqual(history[0]["activity_type"], "ASSESSMENT_ATTEMPT_COMPLETED")
        self.assertEqual(history[0]["details"]["score"], 4.0)
        self.assertEqual(history[0]["details"]["percentage"], 80.0)

    async def test_in_progress_assessment_does_not_count_as_completed(self):
        self._seed_learning_records(assessment_status="READY", attempt_status="IN_PROGRESS", event_type="ASSESSMENT_STARTED")
        detail = (await self.client.get(f"/students/{self.student_id}/lessons/{self.lesson_id}/progress")).json()["data"]
        self.assertEqual(detail["status"], "IN_PROGRESS")
        self.assertFalse(detail["assessment_completed"])
        self.assertEqual(detail["progress_percent"], 25.0)
        summary = (await self.client.get(f"/students/{self.student_id}/progress")).json()["data"]
        self.assertEqual(summary["completed_lessons"], 0)
        self.assertEqual(summary["completed_attempts"], 0)
        self.assertEqual(summary["in_progress_attempts"], 1)

    async def test_history_is_newest_first_and_paginates_without_leaking_other_student(self):
        self._seed_history(3)
        self._seed_history(2, student_id=self.other_student_id)
        first = await self.client.get(f"/students/{self.student_id}/history?limit=2&offset=0")
        self.assertEqual(first.status_code, 200)
        data = first.json()["data"]
        self.assertEqual(len(data["events"]), 2)
        self.assertTrue(data["pagination"]["has_more"])
        self.assertEqual(data["events"][0]["details"]["sequence"], 2)
        second = await self.client.get(f"/students/{self.student_id}/history?limit=2&offset=2")
        self.assertEqual(len(second.json()["data"]["events"]), 1)
        self.assertFalse(second.json()["data"]["pagination"]["has_more"])
        self.assertEqual(second.json()["data"]["pagination"]["total"], 3)

    async def test_empty_history_and_invalid_pagination(self):
        empty = await self.client.get(f"/students/{self.student_id}/history")
        self.assertEqual(empty.status_code, 200)
        self.assertEqual(empty.json()["data"]["events"], [])
        self.assertEqual(empty.json()["data"]["pagination"]["total"], 0)
        invalid = await self.client.get(f"/students/{self.student_id}/history?limit=101")
        self.assertEqual(invalid.status_code, 400)

    async def test_video_progress_requires_completed_owned_job_and_is_idempotent(self):
        payload = {"video_watched": True, "video_completed": True, "assessment_completed": False, "progress_percent": 50}
        denied = await self.client.put(f"/students/{self.student_id}/lessons/{self.lesson_id}/progress", json=payload)
        self.assertEqual(denied.status_code, 409)
        from backend.database.database import get_db_session
        from backend.database.models import GenerationJob
        from backend.utils.ids import generate_generation_job_id
        now = datetime.now(timezone.utc)
        db = get_db_session()
        try:
            db.add(GenerationJob(
                generation_job_id=generate_generation_job_id(), student_id=self.student_id,
                lesson_id=self.lesson_id, video_plan_id=None, requested_level=None, job_type="VIDEO",
                status="COMPLETED", progress_percent=100, error_message=None, started_at=now,
                completed_at=now, created_at=now, updated_at=now,
            ))
            db.commit()
        finally:
            db.close()
        saved = await self.client.put(f"/students/{self.student_id}/lessons/{self.lesson_id}/progress", json=payload)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertTrue(saved.json()["data"]["video_watched"])
        self.assertTrue(saved.json()["data"]["video_completed"])
        self.assertEqual(saved.json()["data"]["progress_percent"], 50.0)
        again = await self.client.put(f"/students/{self.student_id}/lessons/{self.lesson_id}/progress", json=payload)
        self.assertEqual(again.status_code, 200)
        self.assertEqual(again.json()["data"]["lesson_progress_id"], saved.json()["data"]["lesson_progress_id"])

    async def test_auth_ownership_and_invalid_lesson_ids(self):
        unauth = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app, raise_app_exceptions=False), base_url="http://testserver")
        try:
            response = await unauth.get(f"/students/{self.student_id}/history")
            self.assertEqual(response.status_code, 401)
        finally:
            await unauth.aclose()
        mismatch = await self.client.get(f"/students/{self.other_student_id}/progress")
        self.assertEqual(mismatch.status_code, 403)
        foreign_lesson = await self.client.get(f"/students/{self.student_id}/lessons/{self.other_lesson_id}/progress")
        self.assertEqual(foreign_lesson.status_code, 403)
        missing = await self.client.get(f"/students/{self.student_id}/lessons/LES_999999/progress")
        self.assertEqual(missing.status_code, 404)
        invalid = await self.client.get(f"/students/{self.student_id}/lessons/not-an-id/progress")
        self.assertEqual(invalid.status_code, 400)
