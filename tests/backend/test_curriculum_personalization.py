"""Isolated API integration tests for private curriculum lesson derivatives."""
from __future__ import annotations

import asyncio
import gc
import json
import os
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import httpx


def content(topic: str, level: int):
    return {
        "topic": topic,
        "level": level,
        "title": f"{topic} at level {level}",
        "objective": f"Understand {topic.lower()} at level {level}.",
        "prerequisites": [],
        "explanation": f"A clear explanation of {topic.lower()}.",
        "concepts": [{
            "name": f"{topic} concept",
            "description": f"The main idea in {topic.lower()}.",
            "difficulty": ("FOUNDATIONAL", "INTERMEDIATE", "ADVANCED")[level - 1],
            "importance": 1.0,
        }],
        "examples": [f"An example of {topic.lower()}"],
        "important_points": [f"Remember {topic.lower()}"],
        "visual_requirements": [],
        "assessment_points": [f"Explain {topic.lower()}"],
    }


class CurriculumPersonalizationApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(prefix="wh-personalization-")
        self.dotenv_patcher = patch("backend.config.settings.load_dotenv", return_value=False)
        self.dotenv_patcher.start()
        self.previous = {key: os.environ.get(key) for key in (
            "WH_DATABASE_PATH", "WH_GENERATED_ROOT", "WH_SESSION_SECRET",
        )}
        os.environ["WH_DATABASE_PATH"] = str(Path(self.temp_dir.name) / "personalization.sqlite")
        os.environ["WH_GENERATED_ROOT"] = str(Path(self.temp_dir.name) / "generated")
        os.environ["WH_SESSION_SECRET"] = "curriculum-personalization-test-session-secret"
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
        self.student_id = await self._register(self.client, "personalize-one@example.test")
        self.other_student_id = await self._register(self.other_client, "personalize-two@example.test")
        from backend.database.database import get_db_session
        from backend.database.models import LearningPathItem
        db = get_db_session()
        try:
            item = db.query(LearningPathItem).filter_by(sequence_number=1).one()
            self.source_id = item.lesson_id
            self.second_source_id = db.query(LearningPathItem).filter_by(sequence_number=2).one().lesson_id
        finally:
            db.close()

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
        self.dotenv_patcher.stop()
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        gc.collect()
        self.temp_dir.cleanup()

    async def _register(self, client, email):
        response = await client.post("/auth/register", json={
            "name": "Curriculum Learner", "email": email, "password": "safe test password",
        })
        self.assertEqual(response.status_code, 201, response.text)
        student_id = response.json()["data"]["student_id"]
        login = await client.post("/auth/login", json={"email": email, "password": "safe test password"})
        self.assertEqual(login.status_code, 200, login.text)
        return student_id

    def _rows(self, model):
        from backend.database.database import get_db_session
        db = get_db_session()
        try:
            return db.query(model).all()
        finally:
            db.close()

    def _derivatives(self):
        from backend.database.models import Lesson
        return [row for row in self._rows(Lesson) if row.source_curriculum_lesson_id is not None]

    async def test_authentication_invalid_levels_and_non_curriculum_ids(self):
        anonymous = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://testserver")
        try:
            response = await anonymous.post(f"/curriculum-lessons/{self.source_id}/personalize", json={"level": 1})
            self.assertEqual(response.status_code, 401)
        finally:
            await anonymous.aclose()
        for level in (0, 4, "1"):
            response = await self.client.post(f"/curriculum-lessons/{self.source_id}/personalize", json={"level": level})
            self.assertEqual(response.status_code, 400, response.text)
        response = await self.client.post("/curriculum-lessons/LES_999999/personalize", json={"level": 1})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self._derivatives(), [])

    async def test_curated_first_open_reuse_and_assessment_video_integration(self):
        from backend.database.models import Assessment, GeneratedAsset, LearningHistory, Lesson, LessonProgress
        with patch("backend.services.curriculum_personalization_service.generate_lesson_content") as generator:
            first = await self.client.post(f"/curriculum-lessons/{self.source_id}/personalize", json={"level": 1})
            self.assertEqual(first.status_code, 200, first.text)
            generator.assert_not_called()
            second = await self.client.post(f"/curriculum-lessons/{self.source_id}/personalize", json={"level": 1})
            self.assertEqual(second.status_code, 200, second.text)
            self.assertTrue(second.json()["data"]["reused_existing"])
        first_data = first.json()["data"]
        lesson_data = first_data["lesson"]
        self.assertFalse(first_data["reused_existing"])
        self.assertEqual(first_data["source_curriculum_lesson_id"], self.source_id)
        self.assertEqual(lesson_data["student_id"], self.student_id)
        self.assertEqual(lesson_data["source_curriculum_lesson_id"], self.source_id)
        self.assertIsNone(lesson_data["learning_path_id"])
        self.assertEqual(second.json()["data"]["lesson"]["lesson_id"], lesson_data["lesson_id"])
        self.assertEqual(sum(row.source_curriculum_lesson_id == self.source_id for row in self._derivatives()), 1)
        source_before = await self.client.get(f"/lessons/{self.source_id}")
        self.assertIsNone(source_before.json()["data"]["lesson"]["lesson_json"])
        db_rows = self._rows(LessonProgress)
        self.assertEqual(db_rows, [])  # opening theory is not progress evidence

        # Existing assessment service accepts the student-owned derivative's
        # stored lesson_json and mappings; no schema or route is forked.
        question = {
            "concept_name": lesson_data["lesson_json"]["concepts"][0]["name"],
            "question_type": "MCQ", "question_text": "Choose the correct idea.",
            "options": ["A", "B"], "correct_answer": "A", "explanation": "A is correct.",
            "difficulty": "1", "marks": 1.0,
        }
        with patch("backend.services.assessment_service.generate_assessment_questions", return_value=[question] * 5):
            assessment = await self.client.post(f"/lessons/{lesson_data['lesson_id']}/assessment", json={})
        self.assertEqual(assessment.status_code, 201, assessment.text)
        self.assertEqual(assessment.json()["data"]["lesson_id"], lesson_data["lesson_id"])

        # Video job input resolves the derivative's validated content. The
        # worker is patched only to prevent media generation in this unit test.
        with patch("backend.api.videos.run_video_generation_job") as worker:
            video = await self.client.post(f"/lessons/{lesson_data['lesson_id']}/video", json={})
            self.assertEqual(video.status_code, 201, video.text)
            worker.assert_called_once_with(video.json()["data"]["generation_job_id"])
        denied = await self.other_client.post(f"/lessons/{lesson_data['lesson_id']}/video", json={})
        self.assertEqual(denied.status_code, 403)

        self.assertEqual(len([row for row in self._rows(Lesson) if row.source_curriculum_lesson_id == self.source_id]), 1)
        self.assertEqual(sum(row.entity_id == lesson_data["lesson_id"] for row in self._rows(LearningHistory)), 1)
        self.assertEqual(self._rows(GeneratedAsset), [])
        self.assertEqual(len(self._rows(Assessment)), 1)

    async def test_level_variants_and_students_are_isolated(self):
        with patch("backend.services.curriculum_personalization_service.generate_lesson_content", side_effect=lambda _sid, topic, level, *_: content(topic, level)) as generator:
            level_two = await self.client.post(f"/curriculum-lessons/{self.second_source_id}/personalize", json={"level": 2})
            self.assertEqual(level_two.status_code, 200, level_two.text)
            level_three = await self.client.post(f"/curriculum-lessons/{self.second_source_id}/personalize", json={"level": 3})
            self.assertEqual(level_three.status_code, 200, level_three.text)
            other = await self.other_client.post(f"/curriculum-lessons/{self.second_source_id}/personalize", json={"level": 2})
            self.assertEqual(other.status_code, 200, other.text)
            self.assertEqual(generator.call_count, 3)
        first_ids = {level_two.json()["data"]["lesson"]["lesson_id"], level_three.json()["data"]["lesson"]["lesson_id"]}
        self.assertEqual(level_two.json()["data"]["lesson"]["level"], 2)
        self.assertEqual(level_three.json()["data"]["lesson"]["level"], 3)
        self.assertEqual(other.json()["data"]["lesson"]["student_id"], self.other_student_id)
        self.assertNotIn(other.json()["data"]["lesson"]["lesson_id"], first_ids)
        self.assertEqual(len([row for row in self._derivatives() if row.source_curriculum_lesson_id == self.second_source_id]), 3)

    async def test_corrupt_saved_derivative_is_not_overwritten(self):
        first = await self.client.post(f"/curriculum-lessons/{self.source_id}/personalize", json={"level": 1})
        self.assertEqual(first.status_code, 200, first.text)
        lesson_id = first.json()["data"]["lesson"]["lesson_id"]
        from backend.database.database import get_db_session
        from backend.database.models import Lesson
        db = get_db_session()
        try:
            db.get(Lesson, lesson_id).lesson_json = "{broken"
            db.commit()
        finally:
            db.close()
        with patch("backend.services.curriculum_personalization_service.generate_lesson_content") as generator:
            response = await self.client.post(f"/curriculum-lessons/{self.source_id}/personalize", json={"level": 1})
            generator.assert_not_called()
        self.assertEqual(response.status_code, 409)
        self.assertEqual(len(self._derivatives()), 1)

    async def test_provider_and_validation_failures_do_not_persist_partial_derivatives(self):
        from backend.ai.groq_client import GroqTimeoutError
        with patch("backend.services.curriculum_personalization_service.generate_lesson_content", side_effect=GroqTimeoutError(category="read_timeout")):
            failure = await self.client.post(f"/curriculum-lessons/{self.second_source_id}/personalize", json={"level": 2})
        self.assertEqual(failure.status_code, 500)
        self.assertEqual(failure.json()["error"]["code"], "AI_GENERATION_FAILED")
        with patch("backend.services.curriculum_personalization_service.generate_lesson_content", return_value={"topic": "wrong", "level": 2}):
            invalid = await self.client.post(f"/curriculum-lessons/{self.second_source_id}/personalize", json={"level": 2})
        self.assertEqual(invalid.status_code, 422)
        self.assertEqual(self._derivatives(), [])

    async def test_transaction_failure_rolls_back_lesson_concepts_and_history(self):
        from sqlalchemy.exc import SQLAlchemyError
        from backend.database.models import Concept, LearningHistory, LessonConcept
        with patch("backend.services.curriculum_personalization_service.generate_lesson_content", side_effect=lambda _sid, topic, level, *_: content(topic, level)), \
             patch("backend.services.curriculum_personalization_service.repositories.create_history_event", side_effect=SQLAlchemyError("isolated failure")):
            response = await self.client.post(f"/curriculum-lessons/{self.second_source_id}/personalize", json={"level": 2})
        self.assertEqual(response.status_code, 500)
        self.assertEqual(self._derivatives(), [])
        self.assertEqual(self._rows(Concept), [])
        self.assertEqual(self._rows(LessonConcept), [])
        self.assertEqual(self._rows(LearningHistory), [])

    async def test_concurrent_requests_return_one_valid_derivative(self):
        barrier = threading.Barrier(2)
        def provider(_student_id, topic, level, *_):
            barrier.wait(timeout=5)
            return content(topic, level)
        with patch("backend.services.curriculum_personalization_service.generate_lesson_content", side_effect=provider) as generator:
            results = await asyncio.gather(*(
                self.client.post(f"/curriculum-lessons/{self.second_source_id}/personalize", json={"level": 2})
                for _ in range(2)
            ))
        self.assertEqual([item.status_code for item in results], [200, 200])
        self.assertEqual(generator.call_count, 2)
        ids = {item.json()["data"]["lesson"]["lesson_id"] for item in results}
        self.assertEqual(len(ids), 1)
        self.assertEqual(sum(row.source_curriculum_lesson_id == self.second_source_id for row in self._derivatives()), 1)
        self.assertEqual(sum(row.entity_id in ids for row in self._rows(__import__("backend.database.models", fromlist=["LearningHistory"]).LearningHistory)), 1)

    async def test_derivative_assessment_completion_projects_once_to_curriculum_path(self):
        from backend.database.database import get_db_session
        from backend.database.models import Assessment, AssessmentAttempt, Lesson
        with patch("backend.services.curriculum_personalization_service.generate_lesson_content", side_effect=lambda _sid, topic, level, *_: content(topic, level)):
            first = await self.client.post(f"/curriculum-lessons/{self.source_id}/personalize", json={"level": 2})
            second = await self.client.post(f"/curriculum-lessons/{self.source_id}/personalize", json={"level": 3})
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(second.status_code, 200, second.text)
        now = datetime.now(timezone.utc)
        db = get_db_session()
        try:
            for number, derivative in enumerate((first, second), start=1):
                lesson_id = derivative.json()["data"]["lesson"]["lesson_id"]
                db.add(Assessment(
                    assessment_id=f"ASM_00000{number}", lesson_id=lesson_id, student_id=self.student_id,
                    title="Assessment", instructions="Answer.", total_questions=5, status="COMPLETED",
                    created_at=now, updated_at=now,
                ))
                db.add(AssessmentAttempt(
                    attempt_id=f"ATT_00000{number}", assessment_id=f"ASM_00000{number}", student_id=self.student_id,
                    attempt_number=1, score=5.0, percentage=100.0, status="COMPLETED",
                    started_at=now, completed_at=now,
                ))
            db.commit()
        finally:
            db.close()
        progress = await self.client.get(f"/students/{self.student_id}/progress")
        self.assertEqual(progress.status_code, 200, progress.text)
        self.assertEqual(progress.json()["data"]["completed_lessons"], 1)
        self.assertEqual(progress.json()["data"]["available_lessons"], 64)
        dashboard = await self.client.get(f"/students/{self.student_id}/dashboard")
        self.assertEqual(dashboard.status_code, 200, dashboard.text)
        path = dashboard.json()["data"]["learning_paths"][0]
        self.assertEqual(path["completed_required_lessons"], 1)
        self.assertEqual(path["next_lesson"]["sequence_number"], 2)
        recs = await self.client.get(f"/students/{self.student_id}/recommendations")
        next_item = next(row for row in recs.json()["data"]["recommendations"] if row["recommendation_type"] == "NEXT_LESSON")
        self.assertEqual(next_item["lesson_id"], self.second_source_id)
        source = next(row for row in self._rows(Lesson) if row.lesson_id == self.source_id)
        self.assertIsNone(source.lesson_json)

    async def test_failed_video_job_can_be_retried_without_regenerating_theory(self):
        from backend.database.database import get_db_session
        from backend.database.models import GenerationJob
        with patch("backend.services.curriculum_personalization_service.generate_lesson_content", side_effect=lambda _sid, topic, level, *_: content(topic, level)) as theory:
            derivative = await self.client.post(f"/curriculum-lessons/{self.second_source_id}/personalize", json={"level": 2})
            self.assertEqual(derivative.status_code, 200, derivative.text)
            lesson_id = derivative.json()["data"]["lesson"]["lesson_id"]
            with patch("backend.api.videos.run_video_generation_job"):
                first = await self.client.post(f"/lessons/{lesson_id}/video", json={})
            db = get_db_session()
            try:
                job = db.get(GenerationJob, first.json()["data"]["generation_job_id"])
                job.status = "FAILED"
                db.commit()
            finally:
                db.close()
            with patch("backend.api.videos.run_video_generation_job"):
                retry = await self.client.post(f"/lessons/{lesson_id}/video", json={})
            self.assertEqual(retry.status_code, 201, retry.text)
            theory.assert_called_once()


if __name__ == "__main__":
    unittest.main()
