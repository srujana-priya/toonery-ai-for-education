"""Dashboard and recommendation integration tests use isolated SQLite data."""
import gc
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import httpx


class DashboardRecommendationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.settings_patcher = patch("backend.config.settings.load_dotenv", return_value=False)
        self.settings_patcher.start()
        self.previous = {key: os.environ.get(key) for key in (
            "WH_DATABASE_PATH", "WH_GENERATED_ROOT", "WH_SESSION_SECRET",
        )}
        os.environ["WH_DATABASE_PATH"] = str(Path(self.temp_dir.name) / "dashboard.sqlite")
        os.environ["WH_GENERATED_ROOT"] = str(Path(self.temp_dir.name) / "generated")
        os.environ["WH_SESSION_SECRET"] = "dashboard-recommendation-test-session-secret"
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
        self.student_id = await self._register(self.client, "dashboard-one@example.test")
        self.other_student_id = await self._register(self.other_client, "dashboard-two@example.test")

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
            "name": "Dashboard Learner", "email": email, "password": "safe test password",
        })
        self.assertEqual(response.status_code, 201, response.text)
        student_id = response.json()["data"]["student_id"]
        login = await client.post("/auth/login", json={"email": email, "password": "safe test password"})
        self.assertEqual(login.status_code, 200, login.text)
        return student_id

    def _seed_global_path_activity(self):
        from backend.database.database import get_db_session
        from backend.database.models import Assessment, AssessmentAttempt, Concept, ConceptRelationship, Knowledge, LessonConcept
        from backend.database.repositories import get_dashboard_path_rows
        from backend.utils.ids import generate_assessment_id, generate_attempt_id

        db = get_db_session()
        now = datetime.now(timezone.utc)
        try:
            rows = get_dashboard_path_rows(db, self.student_id)
            path_rows = [(path, item, lesson) for path, _course, item, lesson in rows
                         if path.student_id is None and item is not None and lesson is not None]
            path = path_rows[0][0]
            items = [(item, lesson) for candidate_path, item, lesson in path_rows
                     if candidate_path.learning_path_id == path.learning_path_id]
            items.sort(key=lambda pair: pair[0].sequence_number)
            first, second = items[0][1], items[1][1]
            db.add_all([
                Concept(concept_id="CON_900001", name="Dashboard prerequisite", description="Prerequisite concept.", difficulty="FOUNDATIONAL", created_at=now, updated_at=now),
                Concept(concept_id="CON_900002", name="Dashboard target", description="Target concept.", difficulty="INTERMEDIATE", created_at=now, updated_at=now),
                ConceptRelationship(relationship_id="REL_900001", from_concept_id="CON_900001", to_concept_id="CON_900002", relationship_type="PREREQUISITE_OF", strength=1.0, created_at=now),
                LessonConcept(lesson_id=first.lesson_id, concept_id="CON_900001", importance=1.0),
                LessonConcept(lesson_id=second.lesson_id, concept_id="CON_900002", importance=1.0),
                Knowledge(knowledge_id="KNO_900001", student_id=self.student_id, concept_id="CON_900002", mastery_score=0.2, confidence_score=0.2, status="WEAK", attempt_count=1, correct_count=0, last_assessed_at=now, updated_at=now),
            ])
            assessment_id = generate_assessment_id()
            attempt_id = generate_attempt_id()
            db.add(Assessment(assessment_id=assessment_id, lesson_id=first.lesson_id, student_id=self.student_id,
                             title="First lesson check", instructions="Persisted test evidence.", total_questions=1,
                             status="COMPLETED", created_at=now - timedelta(minutes=2), updated_at=now))
            db.add(AssessmentAttempt(attempt_id=attempt_id, assessment_id=assessment_id, student_id=self.student_id,
                                     attempt_number=1, score=1.0, percentage=100.0, status="COMPLETED",
                                     started_at=now - timedelta(minutes=1), completed_at=now))
            db.commit()
            return path, first, second
        finally:
            db.close()

    async def test_dashboard_is_authenticated_and_student_scoped(self):
        unauth = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app, raise_app_exceptions=False), base_url="http://testserver")
        try:
            response = await unauth.get(f"/students/{self.student_id}/dashboard")
            self.assertEqual(response.status_code, 401)
        finally:
            await unauth.aclose()
        mismatch = await self.client.get(f"/students/{self.other_student_id}/dashboard")
        self.assertEqual(mismatch.status_code, 403)
        invalid = await self.client.get("/students/not-an-id/dashboard")
        self.assertEqual(invalid.status_code, 400)
        own = await self.client.get(f"/students/{self.student_id}/dashboard")
        self.assertEqual(own.status_code, 200, own.text)
        self.assertEqual(own.json()["success"], True)
        self.assertEqual(own.json()["data"]["student_id"], self.student_id)
        other = await self.other_client.get(f"/students/{self.other_student_id}/dashboard")
        self.assertEqual(other.status_code, 200, other.text)
        self.assertEqual(other.json()["data"]["student_id"], self.other_student_id)
        self.assertEqual(other.json()["data"]["recommendations"], [])

    async def test_empty_dashboard_uses_available_not_enrolled_language_and_zero_activity(self):
        response = await self.client.get(f"/students/{self.student_id}/dashboard")
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()["data"]
        self.assertEqual(data["progress"]["completed_lessons"], 0)
        self.assertEqual(data["progress"]["completion_percent"], 0.0)
        self.assertEqual(data["recent_activity"], [])
        self.assertEqual(data["recommendations"], [])
        self.assertTrue(data["learning_paths"])
        self.assertTrue(all("title" in path for path in data["learning_paths"]))

    async def test_dashboard_counts_completed_assessment_and_recommendations_are_explainable_and_idempotent(self):
        path, first, second = self._seed_global_path_activity()
        response = await self.client.get(f"/students/{self.student_id}/dashboard")
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()["data"]
        path_data = next(item for item in data["learning_paths"] if item["learning_path_id"] == path.learning_path_id)
        self.assertEqual(path_data["total_required_lessons"], 64)
        self.assertEqual(path_data["completed_required_lessons"], 1)
        self.assertEqual(path_data["next_lesson"]["lesson_id"], second.lesson_id)
        rec_types = {item["recommendation_type"] for item in data["recommendations"]}
        self.assertIn("PREREQUISITE", rec_types)
        self.assertIn("NEXT_LESSON", rec_types)
        prerequisite = next(item for item in data["recommendations"] if item["recommendation_type"] == "PREREQUISITE")
        self.assertIn("no mastery record", prerequisite["reason"])
        self.assertTrue(prerequisite["lesson_id"])
        again = await self.client.get(f"/students/{self.student_id}/recommendations")
        self.assertEqual(again.status_code, 200, again.text)
        self.assertEqual(again.json()["data"]["recommendations"], data["recommendations"])
        self.assertTrue(any(item["entity_type"] == "RECOMMENDATION" for item in data["recent_activity"]))
        from backend.database.database import get_db_session
        from backend.database.models import LearningHistory, Recommendation
        from sqlalchemy import func, select
        db = get_db_session()
        try:
            recommendation_count = db.scalar(select(func.count()).select_from(Recommendation).where(Recommendation.student_id == self.student_id))
            created_event_count = db.scalar(select(func.count()).select_from(LearningHistory).where(LearningHistory.student_id == self.student_id, LearningHistory.event_type == "RECOMMENDATION_CREATED"))
        finally:
            db.close()
        self.assertEqual(recommendation_count, len(data["recommendations"]))
        self.assertEqual(created_event_count, len(data["recommendations"]))

    async def test_recommendation_completion_enforces_ownership_and_records_done(self):
        self._seed_global_path_activity()
        initial = await self.client.get(f"/students/{self.student_id}/recommendations")
        rec = initial.json()["data"]["recommendations"][0]
        wrong_student = await self.other_client.post(f"/recommendations/{rec['recommendation_id']}/complete")
        self.assertEqual(wrong_student.status_code, 403)
        completed = await self.client.post(f"/recommendations/{rec['recommendation_id']}/complete")
        self.assertEqual(completed.status_code, 200, completed.text)
        self.assertEqual(completed.json()["data"], {"recommendation_id": rec["recommendation_id"], "status": "COMPLETED"})
        repeated = await self.client.post(f"/recommendations/{rec['recommendation_id']}/complete")
        self.assertEqual(repeated.status_code, 200)
        self.assertEqual(repeated.json()["data"]["status"], "COMPLETED")
        foreign = await self.client.post("/recommendations/REC_999999/complete")
        self.assertEqual(foreign.status_code, 404)

    async def test_unmapped_weak_concept_does_not_fabricate_a_lesson_recommendation(self):
        from backend.database.database import get_db_session
        from backend.database.models import Concept, Knowledge
        now = datetime.now(timezone.utc)
        db = get_db_session()
        try:
            db.add_all([
                Concept(concept_id="CON_900010", name="Unmapped concept", description="No lesson link.", difficulty="FOUNDATIONAL", created_at=now, updated_at=now),
                Knowledge(knowledge_id="KNO_900010", student_id=self.student_id, concept_id="CON_900010", mastery_score=0.1, confidence_score=0.2, status="WEAK", attempt_count=1, correct_count=0, last_assessed_at=now, updated_at=now),
            ])
            db.commit()
        finally:
            db.close()
        response = await self.client.get(f"/students/{self.student_id}/recommendations")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["data"]["recommendations"], [])

    async def test_low_completed_assessment_creates_evidence_based_remedial_action(self):
        from backend.database.database import get_db_session
        from backend.database.models import Assessment, AssessmentAttempt, Concept, Knowledge, LessonConcept
        from backend.utils.ids import generate_assessment_id, generate_attempt_id
        from backend.database.repositories import get_dashboard_path_rows
        db = get_db_session()
        now = datetime.now(timezone.utc)
        try:
            lesson = next(lesson for _path, _course, item, lesson in get_dashboard_path_rows(db, self.student_id)
                          if item is not None and lesson is not None)
            db.add_all([
                Concept(concept_id="CON_900020", name="Review target", description="A mapped review concept.", difficulty="FOUNDATIONAL", created_at=now, updated_at=now),
                LessonConcept(lesson_id=lesson.lesson_id, concept_id="CON_900020", importance=1.0),
                Knowledge(knowledge_id="KNO_900020", student_id=self.student_id, concept_id="CON_900020", mastery_score=0.2, confidence_score=0.2, status="WEAK", attempt_count=1, correct_count=0, last_assessed_at=now, updated_at=now),
            ])
            assessment_id = generate_assessment_id()
            db.add(Assessment(assessment_id=assessment_id, lesson_id=lesson.lesson_id, student_id=self.student_id,
                             title="Review check", instructions="Persisted low result.", total_questions=1,
                             status="COMPLETED", created_at=now - timedelta(minutes=2), updated_at=now))
            db.add(AssessmentAttempt(attempt_id=generate_attempt_id(), assessment_id=assessment_id, student_id=self.student_id,
                                     attempt_number=1, score=0.0, percentage=40.0, status="COMPLETED",
                                     started_at=now - timedelta(minutes=1), completed_at=now))
            db.commit()
        finally:
            db.close()
        response = await self.client.get(f"/students/{self.student_id}/recommendations")
        self.assertEqual(response.status_code, 200, response.text)
        recommendations = response.json()["data"]["recommendations"]
        remedial = next(item for item in recommendations if item["recommendation_type"] == "REMEDIAL")
        self.assertEqual(remedial["lesson_id"], lesson.lesson_id)
        self.assertIn("40%", remedial["reason"])
