"""Synchronous transaction/recovery coverage for curriculum derivatives."""
import gc
import os
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from backend.database.models import (
    Base, Concept, Course, LearningHistory, LearningPath, LearningPathItem,
    Lesson, LessonConcept, Student,
)


def lesson_content(topic, level):
    return {
        "topic": topic, "level": level, "title": f"{topic} level {level}",
        "objective": f"Understand {topic}.", "prerequisites": [],
        "explanation": f"Explanation of {topic}.",
        "concepts": [{"name": f"{topic} idea", "description": "The central idea.",
                      "difficulty": ("FOUNDATIONAL", "INTERMEDIATE", "ADVANCED")[level - 1], "importance": 1.0}],
        "examples": [], "important_points": [], "visual_requirements": [], "assessment_points": [],
    }


class CurriculumPersonalizationServiceTests(unittest.TestCase):
    def setUp(self):
        test_temp_root = Path(__file__).resolve().parents[2] / ".test_tmp"
        test_temp_root.mkdir(exist_ok=True)
        self.temp_dir = tempfile.TemporaryDirectory(prefix="wh-personalization-service-", dir=test_temp_root)
        self.previous = {key: os.environ.get(key) for key in (
            "WH_DATABASE_PATH", "WH_GENERATED_ROOT", "WH_SESSION_SECRET",
        )}
        os.environ["WH_DATABASE_PATH"] = str(Path(self.temp_dir.name) / "service.sqlite")
        os.environ["WH_GENERATED_ROOT"] = str(Path(self.temp_dir.name) / "generated")
        os.environ["WH_SESSION_SECRET"] = "service-personalization-test-secret"
        from backend.config.settings import get_settings
        from backend.database.database import _get_session_factory, get_engine
        get_settings.cache_clear()
        _get_session_factory.cache_clear()
        if get_engine.cache_info().currsize:
            get_engine().dispose(close=True)
        get_engine.cache_clear()
        self.engine = create_engine(f"sqlite:///{Path(self.temp_dir.name, 'service.sqlite').as_posix()}")
        @event.listens_for(self.engine, "connect")
        def enable_foreign_keys(connection, _record):
            connection.execute("PRAGMA foreign_keys=ON")
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine, expire_on_commit=False)
        now = datetime.now(timezone.utc)
        self.db.add(Student(student_id="STU_000001", name="Test", email="personalization-service@example.test",
                            password_hash="hash", created_at=now, updated_at=now, is_active=True))
        self.db.flush()
        self.db.add(Course(course_id="CRS_000001", title="Data Structures", description="Course.",
                           difficulty="Foundational", created_by=None, is_active=True, created_at=now, updated_at=now))
        self.db.flush()
        self.db.add(LearningPath(learning_path_id="LP_000001", course_id="CRS_000001", student_id=None,
                                 title="Path", description="Path.", path_type="PREDEFINED", created_at=now, updated_at=now))
        self.db.flush()
        self.db.add(Lesson(lesson_id="LES_000002", learning_path_id="LP_000001", student_id=None,
                           source_curriculum_lesson_id=None, topic="Arrays", level=None, title="Arrays",
                           objective=None, original_input=None, notes=None, lesson_json=None, status=None,
                           created_at=now, updated_at=now))
        self.db.flush()
        self.db.add(Lesson(lesson_id="LES_000003", learning_path_id="LP_000001", student_id=None,
                           source_curriculum_lesson_id=None, topic="Queues", level=None, title="Queues",
                           objective=None, original_input=None, notes=None, lesson_json=None, status=None,
                           created_at=now, updated_at=now))
        self.db.flush()
        self.db.add(Lesson(lesson_id="LES_000001", learning_path_id="LP_000001", student_id=None,
                           source_curriculum_lesson_id=None, topic="Introduction to Data Structures", level=None,
                           title="Introduction to Data Structures", objective=None, original_input=None,
                           notes=None, lesson_json=None, status=None, created_at=now, updated_at=now))
        self.db.flush()
        self.db.add(LearningPathItem(learning_path_item_id="LPI_000001", learning_path_id="LP_000001",
                                     lesson_id="LES_000002", sequence_number=1, is_required=True, created_at=now))
        self.db.add(LearningPathItem(learning_path_item_id="LPI_000002", learning_path_id="LP_000001",
                                     lesson_id="LES_000003", sequence_number=2, is_required=True, created_at=now))
        self.db.add(LearningPathItem(learning_path_item_id="LPI_000003", learning_path_id="LP_000001",
                                     lesson_id="LES_000001", sequence_number=3, is_required=True, created_at=now))
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()
        from backend.config.settings import get_settings
        from backend.database.database import _get_session_factory, get_engine
        _get_session_factory.cache_clear()
        get_engine.cache_clear()
        get_settings.cache_clear()
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        gc.collect()
        self.temp_dir.cleanup()

    def test_generation_reuse_and_variant_are_private_and_source_remains_structural(self):
        from backend.services.curriculum_personalization_service import personalize_curriculum_lesson
        with patch("backend.services.curriculum_personalization_service.generate_lesson_content",
                   side_effect=lambda _student, topic, level, *_: lesson_content(topic, level)) as generate:
            first = personalize_curriculum_lesson(self.db, "STU_000001", "LES_000002", 1)
            same = personalize_curriculum_lesson(self.db, "STU_000001", "LES_000002", 1)
            second_level = personalize_curriculum_lesson(self.db, "STU_000001", "LES_000002", 2)
        self.assertFalse(first["reused_existing"])
        self.assertTrue(same["reused_existing"])
        self.assertEqual(first["lesson"].lesson_id, same["lesson"].lesson_id)
        self.assertNotEqual(first["lesson"].lesson_id, second_level["lesson"].lesson_id)
        self.assertEqual(generate.call_count, 2)
        self.assertIsNone(self.db.get(Lesson, "LES_000002").lesson_json)
        derivatives = self.db.query(Lesson).filter(Lesson.source_curriculum_lesson_id == "LES_000002").all()
        self.assertEqual({item.level for item in derivatives}, {1, 2})
        self.assertTrue(all(item.student_id == "STU_000001" and item.learning_path_id is None for item in derivatives))
        self.assertEqual(self.db.query(LessonConcept).count(), 2)
        self.assertEqual(self.db.query(LearningHistory).count(), 2)

    def test_exact_curated_lesson_and_level_skip_provider_generation(self):
        from backend.services.curriculum_personalization_service import personalize_curriculum_lesson
        with patch("backend.services.curriculum_personalization_service.generate_lesson_content") as generate:
            result = personalize_curriculum_lesson(self.db, "STU_000001", "LES_000001", 1)
        generate.assert_not_called()
        self.assertFalse(result["reused_existing"])
        self.assertEqual(result["lesson"].source_curriculum_lesson_id, "LES_000001")
        self.assertEqual(result["lesson"].level, 1)
        self.assertIsNone(self.db.get(Lesson, "LES_000001").lesson_json)

    def test_personalization_route_uses_existing_envelope_and_private_lesson_serializer(self):
        from backend.api.lessons import personalize_curriculum_lesson_route
        from backend.schemas.lesson import CurriculumPersonalizationRequest
        with patch("backend.services.curriculum_personalization_service.generate_lesson_content",
                   side_effect=lambda _student, topic, level, *_: lesson_content(topic, level)):
            response = personalize_curriculum_lesson_route(
                "LES_000002", CurriculumPersonalizationRequest(level=2),
                db=self.db, student_id="STU_000001",
            )
        self.assertEqual(set(response), {"success", "data", "error"})
        self.assertTrue(response["success"])
        self.assertFalse(response["data"]["reused_existing"])
        self.assertEqual(response["data"]["lesson"]["source_curriculum_lesson_id"], "LES_000002")
        self.assertEqual(response["data"]["lesson"]["student_id"], "STU_000001")

    def test_invalid_source_and_provider_failure_leave_no_partial_rows(self):
        from backend.ai.groq_client import GroqTimeoutError
        from backend.services.curriculum_personalization_service import (
            CurriculumPersonalizationError, personalize_curriculum_lesson,
        )
        with self.assertRaises(CurriculumPersonalizationError):
            personalize_curriculum_lesson(self.db, "STU_000001", "LES_999999", 1)
        with patch("backend.services.curriculum_personalization_service.generate_lesson_content",
                   side_effect=GroqTimeoutError(category="read_timeout")):
            with self.assertRaises(GroqTimeoutError):
                personalize_curriculum_lesson(self.db, "STU_000001", "LES_000002", 1)
        self.assertEqual(self.db.query(Lesson).filter(Lesson.source_curriculum_lesson_id.is_not(None)).count(), 0)
        self.assertEqual(self.db.query(Concept).count(), 0)
        self.assertEqual(self.db.query(LearningHistory).count(), 0)

    def test_derivative_enters_existing_assessment_and_video_services(self):
        from backend.assessment.question_generator import AssessmentQuestionGenerationError
        from backend.database.models import Assessment
        from backend.services.assessment_service import AssessmentWorkflowError, create_assessment
        from backend.services.curriculum_personalization_service import personalize_curriculum_lesson
        from backend.services.video_service import create_video_generation_job, resolve_video_request

        with patch("backend.services.curriculum_personalization_service.generate_lesson_content",
                   side_effect=lambda _student, topic, level, *_: lesson_content(topic, level)):
            lesson = personalize_curriculum_lesson(self.db, "STU_000001", "LES_000002", 1)["lesson"]
        question = {
            "concept_name": "arrays idea", "question_type": "MCQ",
            "question_text": "Choose the array property.",
            "options": ["Indexed elements", "Only a top element"],
            "correct_answer": "Indexed elements", "explanation": "Arrays store indexed elements.",
            "marks": 1.0,
        }
        with patch("backend.services.assessment_service.generate_assessment_questions", return_value=[question] * 5):
            assessment = create_assessment(self.db, lesson.lesson_id, "STU_000001")
        self.assertEqual(assessment.lesson_id, lesson.lesson_id)
        self.assertEqual(self.db.query(Assessment).filter_by(lesson_id=lesson.lesson_id).count(), 1)
        resolved = resolve_video_request(self.db, "STU_000001", lesson.lesson_id)
        self.assertEqual(resolved.level, 1)
        self.assertEqual(resolved.lesson_content["topic"], "Arrays")
        first_job = create_video_generation_job(self.db, "STU_000001", lesson.lesson_id)
        first_job.status = "FAILED"
        self.db.commit()
        retry = create_video_generation_job(self.db, "STU_000001", lesson.lesson_id)
        self.assertNotEqual(retry.generation_job_id, first_job.generation_job_id)
        self.assertEqual(self.db.get(Lesson, lesson.lesson_id).lesson_json, lesson.lesson_json)

        with patch("backend.services.curriculum_personalization_service.generate_lesson_content",
                   side_effect=lambda _student, topic, level, *_: lesson_content(topic, level)):
            second = personalize_curriculum_lesson(self.db, "STU_000001", "LES_000003", 1)["lesson"]
        with patch("backend.services.assessment_service.generate_assessment_questions",
                   side_effect=AssessmentQuestionGenerationError):
            with self.assertRaises(AssessmentWorkflowError):
                create_assessment(self.db, second.lesson_id, "STU_000001")
        self.assertIsNotNone(self.db.get(Lesson, second.lesson_id))
        self.assertEqual(self.db.query(Assessment).filter_by(lesson_id=second.lesson_id).count(), 0)

    def test_two_level_attempts_count_as_one_path_lesson_and_next_lesson_stays_ordered(self):
        from backend.database.models import Assessment, AssessmentAttempt
        from backend.services.curriculum_personalization_service import personalize_curriculum_lesson
        from backend.services.dashboard_service import get_student_dashboard
        from backend.services.progress_service import get_student_progress

        now = datetime.now(timezone.utc)
        with patch("backend.services.curriculum_personalization_service.generate_lesson_content",
                   side_effect=lambda _student, topic, level, *_: lesson_content(topic, level)):
            variants = [personalize_curriculum_lesson(self.db, "STU_000001", "LES_000002", level)["lesson"]
                        for level in (1, 3)]
        self.db.commit()
        for number, variant in enumerate(variants, start=1):
            self.db.add(Assessment(
                assessment_id=f"ASM_00000{number}", lesson_id=variant.lesson_id, student_id="STU_000001",
                title="Assessment", instructions="Answer all questions.", total_questions=5, status="COMPLETED",
                created_at=now, updated_at=now,
            ))
            self.db.add(AssessmentAttempt(
                attempt_id=f"ATT_00000{number}", assessment_id=f"ASM_00000{number}", student_id="STU_000001",
                attempt_number=1, score=5.0, percentage=100.0, status="COMPLETED",
                started_at=now, completed_at=now,
            ))
        self.db.commit()

        progress = get_student_progress(self.db, "STU_000001")
        self.assertEqual(progress["completed_lessons"], 1)
        self.assertEqual(progress["available_lessons"], 3)
        dashboard = get_student_dashboard(self.db, "STU_000001")
        path = dashboard["learning_paths"][0]
        self.assertEqual(path["completed_required_lessons"], 1)
        self.assertEqual(path["total_required_lessons"], 3)
        self.assertEqual(path["next_lesson"]["lesson_id"], "LES_000003")
        next_recommendation = next(item for item in dashboard["recommendations"]
                                   if item["recommendation_type"] == "NEXT_LESSON")
        self.assertEqual(next_recommendation["lesson_id"], "LES_000003")
        self.assertIsNone(self.db.get(Lesson, "LES_000002").lesson_json)

    def test_concurrent_service_calls_create_one_derivative_and_one_history_event(self):
        from backend.database.models import LearningHistory
        from backend.services.curriculum_personalization_service import personalize_curriculum_lesson
        barrier = threading.Barrier(2)
        def provider(_student, topic, level, *_):
            barrier.wait(timeout=10)
            return lesson_content(topic, level)
        def run_one():
            with Session(self.engine, expire_on_commit=False) as session:
                result = personalize_curriculum_lesson(session, "STU_000001", "LES_000002", 2)
                return result["lesson"].lesson_id, result["reused_existing"]
        with patch("backend.services.curriculum_personalization_service.generate_lesson_content", side_effect=provider):
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(lambda _index: run_one(), range(2)))
        self.assertEqual(len({item[0] for item in results}), 1)
        self.assertEqual(sum(item[1] for item in results), 1)
        self.assertEqual(self.db.query(Lesson).filter(Lesson.source_curriculum_lesson_id == "LES_000002").count(), 1)
        self.assertEqual(self.db.query(LearningHistory).filter_by(event_type="LESSON_CREATED").count(), 1)
        self.assertEqual(self.db.query(LessonConcept).count(), 1)

    def test_history_failure_rolls_back_all_rows_and_published_directory(self):
        from sqlalchemy.exc import SQLAlchemyError
        from backend.config.settings import get_settings
        from backend.services.lesson_service import LessonPersistenceError
        from backend.services.curriculum_personalization_service import personalize_curriculum_lesson
        with patch("backend.services.curriculum_personalization_service.generate_lesson_content",
                   side_effect=lambda _student, topic, level, *_: lesson_content(topic, level)), \
             patch("backend.services.curriculum_personalization_service.repositories.create_history_event",
                   side_effect=SQLAlchemyError("isolated persistence failure")):
            with self.assertRaises(LessonPersistenceError):
                personalize_curriculum_lesson(self.db, "STU_000001", "LES_000002", 2)
        self.assertEqual(self.db.query(Lesson).filter(Lesson.source_curriculum_lesson_id.is_not(None)).count(), 0)
        self.assertEqual(self.db.query(Concept).count(), 0)
        self.assertEqual(self.db.query(LessonConcept).count(), 0)
        output = Path(get_settings().generated_root)
        self.assertFalse(output.exists() and list(output.rglob("lesson.json")))

    def test_corrupt_derivative_is_rejected_without_regeneration(self):
        from backend.services.curriculum_personalization_service import (
            CurriculumPersonalizationError, personalize_curriculum_lesson,
        )
        with patch("backend.services.curriculum_personalization_service.generate_lesson_content",
                   side_effect=lambda _student, topic, level, *_: lesson_content(topic, level)):
            first = personalize_curriculum_lesson(self.db, "STU_000001", "LES_000002", 1)
        first["lesson"].lesson_json = "{broken"
        self.db.commit()
        with patch("backend.services.curriculum_personalization_service.generate_lesson_content") as generator:
            with self.assertRaises(CurriculumPersonalizationError):
                personalize_curriculum_lesson(self.db, "STU_000001", "LES_000002", 1)
            generator.assert_not_called()
        self.assertEqual(self.db.query(Lesson).filter(Lesson.source_curriculum_lesson_id == "LES_000002").count(), 1)


if __name__ == "__main__":
    unittest.main()
