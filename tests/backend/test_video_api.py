"""Tests for the video request-validation/API foundation (no Gemini calls)."""
from __future__ import annotations

import json
import itertools
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.api.dependencies import get_current_student_id, get_db
from backend.database.models import Base, GenerationJob, Lesson, Student
from backend.database.database import (
    _upgrade_generation_job_schema,
    _upgrade_generation_job_status_schema,
)
from backend.main import create_app
from backend.services.video_service import (
    VideoRequestError,
    create_video_generation_job,
    resolve_video_request,
    resolve_video_job_input,
)


def lesson_content(level: int) -> dict:
    return {
        "topic": "Stacks",
        "level": level,
        "title": "Stacks",
        "objective": "Explain a stack.",
        "prerequisites": [],
        "explanation": "A stack follows last in, first out.",
        "concepts": [{
            "name": "Stack",
            "description": "A last in, first out data structure.",
            "difficulty": "FOUNDATIONAL",
            "importance": 1.0,
        }],
        "examples": [],
        "important_points": [],
        "visual_requirements": [],
        "assessment_points": [],
    }


class VideoApiFoundationTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine, expire_on_commit=False)
        now = datetime.now(timezone.utc)
        self.db.add_all([
            Student(student_id="STU_000001", name="A", email="a@example.test", password_hash="x", created_at=now, updated_at=now, is_active=True),
            Student(student_id="STU_000002", name="B", email="b@example.test", password_hash="x", created_at=now, updated_at=now, is_active=True),
            Lesson(lesson_id="LES_000001", student_id=None, learning_path_id=None, topic="Introduction to Data Structures", title="Introduction to Data Structures", level=None, objective=None, original_input=None, notes=None, lesson_json=None, status=None, created_at=now, updated_at=now),
            Lesson(lesson_id="LES_000002", student_id="STU_000001", learning_path_id=None, topic="Stacks", title="Stacks", level=2, objective="Explain a stack.", original_input="", notes=None, lesson_json=json.dumps(lesson_content(2)), status="GENERATED", created_at=now, updated_at=now),
            Lesson(lesson_id="LES_000003", student_id="STU_000002", learning_path_id=None, topic="Private topic", title="Private topic", level=1, objective="Explain it.", original_input="", notes=None, lesson_json=json.dumps(lesson_content(1)), status="GENERATED", created_at=now, updated_at=now),
            Lesson(lesson_id="LES_000004", student_id="STU_000001", learning_path_id=None, topic="Broken", title="Broken", level=2, objective="Explain it.", original_input="", notes=None, lesson_json="{broken", status="GENERATED", created_at=now, updated_at=now),
            Lesson(lesson_id="LES_000005", student_id="STU_000001", learning_path_id=None, topic="Queues", title="Queues", level=1, objective="Explain a queue.", original_input="", notes=None, lesson_json=json.dumps(lesson_content(1)), status="GENERATED", created_at=now, updated_at=now),
            Lesson(lesson_id="LES_000006", student_id="STU_000001", learning_path_id=None, topic="Trees", title="Trees", level=3, objective="Explain a tree.", original_input="", notes=None, lesson_json=json.dumps(lesson_content(3)), status="GENERATED", created_at=now, updated_at=now),
        ])
        self.db.commit()
        self.job_ids = itertools.count(1)
        self.job_id_patcher = patch(
            "backend.services.video_service.generate_generation_job_id",
            side_effect=lambda: f"JOB_{next(self.job_ids):06d}",
        )
        self.job_id_patcher.start()
        self.worker_patcher = patch("backend.api.videos.run_video_generation_job")
        self.worker_task = self.worker_patcher.start()
        self.current_student_id = "STU_000001"
        self.app = create_app()

        def override_db():
            yield self.db

        self.app.dependency_overrides[get_db] = override_db
        self.app.dependency_overrides[get_current_student_id] = lambda: self.current_student_id
        self.client = TestClient(self.app)

    def tearDown(self):
        self.worker_patcher.stop()
        self.job_id_patcher.stop()
        self.client.close()
        self.app.dependency_overrides.clear()
        self.db.close()
        Base.metadata.drop_all(self.engine)
        self.engine.dispose()

    def job_count(self) -> int:
        return len(self.db.scalars(select(GenerationJob)).all())

    def test_valid_global_request_creates_queued_job(self):
        self.assertIn("/lessons/{lesson_id}/video", self.app.openapi()["paths"])
        response = self.client.post("/lessons/LES_000001/video", json={"level": 1})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json(), {
            "success": True,
            "data": {
                "generation_job_id": "JOB_000001",
                "lesson_id": "LES_000001",
                "video_plan_id": None,
                "status": "QUEUED",
                "progress_percent": 0.0,
            },
            "error": None,
        })
        job = self.db.get(GenerationJob, "JOB_000001")
        self.assertEqual(job.student_id, "STU_000001")
        self.assertEqual(job.status, "QUEUED")
        self.assertEqual(job.progress_percent, 0.0)
        self.assertIsNone(job.video_plan_id)
        self.assertIsNone(job.started_at)
        self.assertIsNone(job.completed_at)
        self.assertEqual(job.requested_level, 1)
        global_lesson = self.db.get(Lesson, "LES_000001")
        self.assertIsNone(global_lesson.student_id)
        self.assertIsNone(global_lesson.lesson_json)
        self.worker_task.assert_called_once_with("JOB_000001")

    def test_missing_or_invalid_global_level_is_rejected_without_job(self):
        missing = self.client.post("/lessons/LES_000001/video")
        invalid = self.client.post("/lessons/LES_000001/video", json={"level": 4})
        self.assertEqual(missing.status_code, 400)
        self.assertEqual(missing.json()["error"]["code"], "INVALID_INPUT")
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(invalid.json()["error"]["code"], "INVALID_INPUT")
        self.assertEqual(self.job_count(), 0)
        self.worker_task.assert_not_called()

    def test_each_valid_explicit_level_is_persisted(self):
        requests = (("LES_000005", 1), ("LES_000002", 2), ("LES_000006", 3))
        for lesson_id, level in requests:
            response = self.client.post(f"/lessons/{lesson_id}/video", json={"level": level})
            self.assertEqual(response.status_code, 201, response.text)
            job = self.db.get(GenerationJob, response.json()["data"]["generation_job_id"])
            self.assertEqual(job.requested_level, level)
        self.assertEqual(self.job_count(), 3)

    def test_database_constraint_rejects_invalid_persisted_level(self):
        now = datetime.now(timezone.utc)
        self.db.add(GenerationJob(
            generation_job_id="JOB_000099",
            student_id="STU_000001",
            lesson_id="LES_000002",
            video_plan_id=None,
            requested_level=4,
            job_type="VIDEO",
            status="QUEUED",
            progress_percent=0,
            error_message=None,
            started_at=None,
            completed_at=None,
            created_at=now,
            updated_at=now,
        ))
        with self.assertRaises(IntegrityError):
            self.db.commit()
        self.db.rollback()
        self.assertEqual(self.job_count(), 0)

    def test_worker_recovers_global_explicit_level_from_job(self):
        response = self.client.post("/lessons/LES_000001/video", json={"level": 1})
        job_id = response.json()["data"]["generation_job_id"]
        recovered = resolve_video_job_input(self.db, job_id)
        self.assertEqual(recovered.lesson_id, "LES_000001")
        self.assertEqual(recovered.level, 1)
        self.assertEqual(recovered.content_version, "global-lesson-content-v1")

    def test_worker_recovers_student_level_when_request_level_is_null(self):
        response = self.client.post("/lessons/LES_000002/video")
        job_id = response.json()["data"]["generation_job_id"]
        job = self.db.get(GenerationJob, job_id)
        self.assertIsNone(job.requested_level)
        recovered = resolve_video_job_input(self.db, job_id)
        self.assertEqual(recovered.level, 2)
        self.assertEqual(recovered.lesson_content["level"], 2)

    def test_worker_rejects_missing_global_level_on_existing_queued_job(self):
        now = datetime.now(timezone.utc)
        job = GenerationJob(
            generation_job_id="JOB_000099",
            student_id="STU_000001",
            lesson_id="LES_000001",
            video_plan_id=None,
            requested_level=None,
            job_type="VIDEO",
            status="QUEUED",
            progress_percent=0,
            error_message=None,
            started_at=None,
            completed_at=None,
            created_at=now,
            updated_at=now,
        )
        self.db.add(job)
        self.db.commit()
        with self.assertRaises(VideoRequestError) as raised:
            resolve_video_job_input(self.db, job.generation_job_id)
        self.assertEqual(raised.exception.code, "VIDEO_INPUT_UNAVAILABLE")
        self.assertEqual(self.job_count(), 1)

    def test_worker_rejects_student_requested_level_conflicting_with_stored_level(self):
        now = datetime.now(timezone.utc)
        job = GenerationJob(
            generation_job_id="JOB_000099",
            student_id="STU_000001",
            lesson_id="LES_000002",
            video_plan_id=None,
            requested_level=1,
            job_type="VIDEO",
            status="QUEUED",
            progress_percent=0,
            error_message=None,
            started_at=None,
            completed_at=None,
            created_at=now,
            updated_at=now,
        )
        self.db.add(job)
        self.db.commit()
        with self.assertRaises(VideoRequestError) as raised:
            resolve_video_job_input(self.db, job.generation_job_id)
        self.assertEqual(raised.exception.code, "VIDEO_INPUT_UNAVAILABLE")

    def test_extra_fields_and_invalid_lesson_id_are_rejected(self):
        extra = self.client.post("/lessons/LES_000001/video", json={"level": 1, "student_id": "STU_000002"})
        bad_id = self.client.post("/lessons/not-an-id/video", json={"level": 1})
        self.assertEqual(extra.status_code, 400)
        self.assertEqual(extra.json()["error"]["code"], "INVALID_INPUT")
        self.assertEqual(bad_id.status_code, 400)
        self.assertEqual(bad_id.json()["error"]["code"], "INVALID_INPUT")
        self.assertEqual(self.job_count(), 0)

    def test_missing_lesson_returns_not_found_without_job(self):
        response = self.client.post("/lessons/LES_000099/video", json={"level": 1})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"]["code"], "LESSON_NOT_FOUND")
        self.assertEqual(self.job_count(), 0)

    def test_unauthenticated_request_uses_existing_session_auth(self):
        self.app.dependency_overrides.pop(get_current_student_id)
        response = self.client.post("/lessons/LES_000001/video", json={"level": 1})
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["error"]["code"], "UNAUTHORIZED")
        self.assertEqual(self.job_count(), 0)
        self.worker_task.assert_not_called()

    def test_cross_student_lesson_is_denied(self):
        response = self.client.post("/lessons/LES_000003/video", json={"level": 1})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["error"]["code"], "FORBIDDEN")
        self.assertEqual(self.job_count(), 0)
        self.worker_task.assert_not_called()

    def test_student_content_uses_stored_level_and_rejects_conflict(self):
        resolved = resolve_video_request(self.db, "STU_000001", "LES_000002")
        self.assertEqual(resolved.level, 2)
        self.assertIsNone(resolved.content_version)
        accepted = self.client.post("/lessons/LES_000002/video")
        conflict = self.client.post("/lessons/LES_000002/video", json={"level": 1})
        self.assertEqual(accepted.status_code, 201)
        self.assertEqual(accepted.json()["data"]["status"], "QUEUED")
        self.assertEqual(conflict.status_code, 400)
        self.assertEqual(conflict.json()["error"]["code"], "INVALID_INPUT")
        self.assertEqual(self.job_count(), 1)

    def test_resolved_student_video_input_carries_only_owners_persisted_notes(self):
        lesson = self.db.get(Lesson, "LES_000002")
        lesson.notes = "Please explain how the top node is selected."
        self.db.commit()
        resolved = resolve_video_request(self.db, "STU_000001", "LES_000002")
        self.assertEqual(resolved.student_notes, "Please explain how the top node is selected.")

        with self.assertRaises(VideoRequestError) as raised:
            resolve_video_request(self.db, "STU_000002", "LES_000002")
        self.assertEqual(raised.exception.code, "FORBIDDEN")

    def test_invalid_persisted_content_fails_before_pipeline_or_job_creation(self):
        response = self.client.post("/lessons/LES_000004/video")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "VIDEO_INPUT_UNAVAILABLE")
        self.assertEqual(self.job_count(), 0)

    def test_validated_request_does_not_call_gemini_or_renderer(self):
        from backend.ai import video_planner
        from backend.video import scene_renderer

        with (
            patch.object(video_planner, "generate_groq_structured_content") as groq_provider,
            patch.object(video_planner, "generate_gemini_structured_content") as gemini_provider,
            patch.object(scene_renderer, "render_scene") as renderer,
        ):
            response = self.client.post("/lessons/LES_000002/video", json={"level": 2})
        groq_provider.assert_not_called()
        gemini_provider.assert_not_called()
        renderer.assert_not_called()
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["data"]["status"], "QUEUED")
        self.assertEqual(self.job_count(), 1)

    def test_repeated_request_is_conflict_and_does_not_create_second_job(self):
        first = self.client.post("/lessons/LES_000001/video", json={"level": 1})
        second = self.client.post("/lessons/LES_000001/video", json={"level": 1})
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 409)
        self.assertEqual(second.json()["error"]["code"], "ACTIVE_VIDEO_JOB_EXISTS")
        self.assertEqual(self.job_count(), 1)
        self.assertEqual(
            [call.args[0] for call in self.worker_task.call_args_list],
            ["JOB_000001", "JOB_000001"],
        )

    def test_duplicate_reschedules_nonqueued_active_job_for_safe_recovery(self):
        first = self.client.post("/lessons/LES_000001/video", json={"level": 1})
        self.assertEqual(first.status_code, 201)
        job = self.db.get(GenerationJob, "JOB_000001")
        job.status = "PLANNING"
        self.db.commit()

        second = self.client.post("/lessons/LES_000001/video", json={"level": 1})

        self.assertEqual(second.status_code, 409)
        self.assertEqual(
            [call.args[0] for call in self.worker_task.call_args_list],
            ["JOB_000001", "JOB_000001"],
        )

    def test_failed_job_can_be_replaced_by_a_fresh_explicit_request(self):
        first = self.client.post("/lessons/LES_000001/video", json={"level": 1})
        self.assertEqual(first.status_code, 201)
        failed = self.db.get(GenerationJob, "JOB_000001")
        failed.status = "FAILED"
        failed.error_message = "VIDEO_GENERATION_FAILED"
        self.db.commit()

        retry = self.client.post("/lessons/LES_000001/video", json={"level": 1})

        self.assertEqual(retry.status_code, 201)
        self.assertEqual(retry.json()["data"]["generation_job_id"], "JOB_000002")
        self.assertEqual(self.job_count(), 2)
        self.assertEqual(
            [call.args[0] for call in self.worker_task.call_args_list],
            ["JOB_000001", "JOB_000002"],
        )

    def test_scheduled_worker_failure_persists_safe_failed_status(self):
        from backend.jobs import generation_job

        def isolated_session():
            return Session(self.engine, expire_on_commit=False)

        with (
            patch.object(generation_job, "get_db_session", side_effect=isolated_session),
            patch.object(
                generation_job,
                "create_video_plan",
                side_effect=generation_job.GeminiAPIError("mock provider failure"),
            ),
            patch(
                "backend.api.videos.run_video_generation_job",
                wraps=generation_job.run_video_generation_job,
            ) as scheduled_worker,
        ):
            response = self.client.post(
                "/lessons/LES_000001/video", json={"level": 1}
            )

        self.assertEqual(response.status_code, 201)
        scheduled_worker.assert_called_once_with("JOB_000001")
        self.db.expire_all()
        job = self.db.get(GenerationJob, "JOB_000001")
        self.assertEqual(job.status, "FAILED")
        self.assertEqual(job.error_message, "AI_GENERATION_FAILED")
        self.assertNotIn("mock provider failure", response.text)

    def test_active_job_scope_allows_another_student_for_global_lesson(self):
        first = self.client.post("/lessons/LES_000001/video", json={"level": 1})
        self.current_student_id = "STU_000002"
        second = self.client.post("/lessons/LES_000001/video", json={"level": 1})
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 201)
        self.assertEqual(self.job_count(), 2)
        self.assertEqual(
            {job.student_id for job in self.db.scalars(select(GenerationJob)).all()},
            {"STU_000001", "STU_000002"},
        )

    def test_status_route_returns_owned_job_and_denies_other_student(self):
        created = self.client.post("/lessons/LES_000001/video", json={"level": 1})
        job_id = created.json()["data"]["generation_job_id"]
        own = self.client.get(f"/generation-jobs/{job_id}")
        self.assertEqual(own.status_code, 200)
        self.assertEqual(own.json()["data"]["job_type"], "VIDEO")
        self.assertEqual(own.json()["data"]["status"], "QUEUED")
        self.current_student_id = "STU_000002"
        denied = self.client.get(f"/generation-jobs/{job_id}")
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(denied.json()["error"]["code"], "FORBIDDEN")

    def test_failed_job_status_exposes_only_the_safe_public_error_code(self):
        created = self.client.post("/lessons/LES_000001/video", json={"level": 1})
        job_id = created.json()["data"]["generation_job_id"]
        job = self.db.get(GenerationJob, job_id)
        job.status = "FAILED"
        job.error_message = "AI_GENERATION_FAILED"
        self.db.commit()

        response = self.client.get(f"/generation-jobs/{job_id}")

        self.assertEqual(response.status_code, 200)
        data = response.json()["data"]
        self.assertEqual(data["error_message"], "AI_GENERATION_FAILED")
        self.assertEqual(
            set(data),
            {"generation_job_id", "lesson_id", "video_plan_id", "job_type", "status", "progress_percent", "error_message"},
        )
        self.assertNotIn("provider_diagnostics", data)
        self.assertNotIn("attempts", data)

    def test_insert_failure_rolls_back_job_and_returns_safe_database_error(self):
        from backend.database import repositories

        def fail_after_flush(db, job):
            db.add(job)
            db.flush()
            raise OperationalError("insert", None, Exception("simulated database failure"))

        with patch.object(repositories, "create_generation_job", side_effect=fail_after_flush):
            response = self.client.post("/lessons/LES_000001/video", json={"level": 1})
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["error"]["code"], "DATABASE_ERROR")
        self.assertNotIn("simulated", response.text)
        self.assertEqual(self.job_count(), 0)

    def test_commit_failure_rolls_back_uncommitted_job(self):
        with patch.object(
            self.db,
            "commit",
            side_effect=OperationalError("commit", None, Exception("simulated commit failure")),
        ):
            response = self.client.post("/lessons/LES_000001/video", json={"level": 1})
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["error"]["code"], "DATABASE_ERROR")
        self.assertNotIn("simulated", response.text)
        self.assertEqual(self.job_count(), 0)

    def test_status_database_error_is_safely_mapped(self):
        from backend.database import repositories

        self.client.post("/lessons/LES_000001/video", json={"level": 1})
        with patch.object(
            repositories,
            "get_generation_job",
            side_effect=OperationalError("select", None, Exception("simulated database failure")),
        ):
            response = self.client.get("/generation-jobs/JOB_000001")
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["error"]["code"], "DATABASE_ERROR")
        self.assertNotIn("simulated", response.text)


class VideoJobConcurrencyTests(unittest.TestCase):
    def test_sqlite_serializes_concurrent_active_job_check_and_create(self):
        temp = tempfile.TemporaryDirectory(prefix="wh-video-job-concurrency-")
        engine = create_engine(
            f"sqlite:///{temp.name}/jobs.sqlite",
            connect_args={"check_same_thread": False, "timeout": 30},
        )
        Base.metadata.create_all(engine)
        now = datetime.now(timezone.utc)
        with Session(engine) as seed:
            seed.add_all([
                Student(student_id="STU_000001", name="A", email="a@example.test", password_hash="x", created_at=now, updated_at=now, is_active=True),
                Lesson(lesson_id="LES_000001", student_id=None, learning_path_id=None, topic="Introduction to Data Structures", title="Introduction to Data Structures", level=None, objective=None, original_input=None, notes=None, lesson_json=None, status=None, created_at=now, updated_at=now),
            ])
            seed.commit()

        barrier = threading.Barrier(2, timeout=15)
        id_lock = threading.Lock()
        next_id = itertools.count(1)
        outcomes = []
        outcome_lock = threading.Lock()

        def create_job():
            with Session(engine, expire_on_commit=False) as db:
                barrier.wait()
                try:
                    job = create_video_generation_job(db, "STU_000001", "LES_000001", 1)
                    outcome = ("created", job.generation_job_id)
                except Exception as exc:
                    from backend.services.video_service import ActiveVideoJobExists
                    outcome = ("duplicate" if isinstance(exc, ActiveVideoJobExists) else "error", type(exc).__name__)
                with outcome_lock:
                    outcomes.append(outcome)

        def next_job_id():
            with id_lock:
                return f"JOB_{next(next_id):06d}"

        try:
            with patch("backend.services.video_service.generate_generation_job_id", side_effect=next_job_id):
                threads = [threading.Thread(target=create_job) for _ in range(2)]
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join(timeout=35)
            self.assertTrue(all(not thread.is_alive() for thread in threads), "concurrent requests did not finish")
            self.assertCountEqual([outcome[0] for outcome in outcomes], ["created", "duplicate"])
            with Session(engine) as verify:
                jobs = verify.scalars(select(GenerationJob)).all()
                self.assertEqual(len(jobs), 1)
                self.assertEqual(jobs[0].status, "QUEUED")
        finally:
            engine.dispose()
            temp.cleanup()


class GenerationJobLifecycleTests(unittest.TestCase):
    def setUp(self):
        VideoApiFoundationTests.setUp(self)

    def tearDown(self):
        VideoApiFoundationTests.tearDown(self)

    def _insert_queued_job(self, job_id="JOB_000099"):
        now = datetime.now(timezone.utc)
        self.db.add(GenerationJob(
            generation_job_id=job_id,
            student_id="STU_000001",
            lesson_id="LES_000001",
            video_plan_id=None,
            job_type="VIDEO",
            status="QUEUED",
            progress_percent=0,
            error_message=None,
            started_at=None,
            completed_at=None,
            created_at=now,
            updated_at=now,
        ))
        self.db.commit()
        return job_id

    def test_lifecycle_claims_advances_and_never_completes_without_media_gate(self):
        from backend.jobs.generation_job import (
            CompletionValidationRequired,
            claim_generation_job,
            update_generation_job_status,
        )

        job_id = self._insert_queued_job()
        claimed = claim_generation_job(self.db, job_id)
        self.assertEqual(claimed.status, "PLANNING")
        self.db.commit()
        expected = [
            "RENDERING_SCENE_PREVIEWS",
            "SCENES_RENDERED",
            "GENERATING_AUDIO",
            "RENDERING_SCENES",
            "GENERATING_SUBTITLES",
            "ASSEMBLING",
        ]
        for index, status in enumerate(expected, start=1):
            job = update_generation_job_status(self.db, job_id, status, index * 12)
            self.assertEqual(job.status, status)
            self.db.commit()
        with self.assertRaises(CompletionValidationRequired):
            update_generation_job_status(self.db, job_id, "COMPLETED", 100)
        self.db.rollback()
        self.assertEqual(self.db.get(GenerationJob, job_id).status, "ASSEMBLING")

    def test_lifecycle_rejects_skipped_preview_and_audio_stages(self):
        from backend.jobs.generation_job import (
            InvalidGenerationJobTransition,
            claim_generation_job,
            update_generation_job_status,
        )

        job_id = self._insert_queued_job()
        claim_generation_job(self.db, job_id)
        self.db.commit()
        with self.assertRaises(InvalidGenerationJobTransition):
            update_generation_job_status(self.db, job_id, "SCENES_RENDERED", 30)
        self.db.rollback()
        update_generation_job_status(
            self.db, job_id, "RENDERING_SCENE_PREVIEWS", 20
        )
        self.db.commit()
        update_generation_job_status(self.db, job_id, "SCENES_RENDERED", 30)
        self.db.commit()
        with self.assertRaises(InvalidGenerationJobTransition):
            update_generation_job_status(self.db, job_id, "RENDERING_SCENES", 40)
        self.db.rollback()
        self.assertEqual(
            self.db.get(GenerationJob, job_id).status, "SCENES_RENDERED"
        )

    def test_new_preview_states_remain_active_for_job_uniqueness(self):
        from backend.jobs.generation_job import claim_generation_job, update_generation_job_status

        job_id = self._insert_queued_job()
        claim_generation_job(self.db, job_id)
        self.db.commit()
        update_generation_job_status(
            self.db, job_id, "RENDERING_SCENE_PREVIEWS", 20
        )
        self.db.commit()

        for next_status, progress in (
            ("RENDERING_SCENE_PREVIEWS", 20),
            ("SCENES_RENDERED", 30),
        ):
            if next_status == "SCENES_RENDERED":
                update_generation_job_status(self.db, job_id, next_status, progress)
                self.db.commit()
            response = self.client.post("/lessons/LES_000001/video", json={"level": 1})
            self.assertEqual(response.status_code, 409)
            self.assertEqual(response.json()["error"]["code"], "ACTIVE_VIDEO_JOB_EXISTS")

    def test_api_serializes_scenes_rendered_without_final_video_fields(self):
        job_id = self._insert_queued_job()
        job = self.db.get(GenerationJob, job_id)
        job.status = "SCENES_RENDERED"
        job.video_plan_id = None
        self.db.commit()

        for status in ("RENDERING_SCENE_PREVIEWS", "SCENES_RENDERED"):
            job.status = status
            self.db.commit()
            response = self.client.get(f"/generation-jobs/{job_id}")
            self.assertEqual(response.status_code, 200)
            data = response.json()["data"]
            self.assertEqual(data["status"], status)
            self.assertNotIn("final_video_path", data)
            self.assertNotIn("video_url", data)

    def test_failure_transition_persists_only_canonical_safe_error_code(self):
        from backend.jobs.generation_job import claim_generation_job, fail_generation_job

        job_id = self._insert_queued_job()
        claim_generation_job(self.db, job_id)
        self.db.commit()
        failed = fail_generation_job(self.db, job_id, "SECRET_KEY_VALUE")
        self.assertEqual(failed.status, "FAILED")
        self.assertEqual(failed.error_message, "VIDEO_GENERATION_FAILED")
        self.assertIsNotNone(failed.completed_at)
        self.db.commit()
        self.assertEqual(self.db.get(GenerationJob, job_id).status, "FAILED")

    def test_both_preview_states_can_transition_to_failed(self):
        from backend.jobs.generation_job import (
            claim_generation_job,
            fail_generation_job,
            update_generation_job_status,
        )

        for job_id, final_preview_status in (
            ("JOB_000097", "RENDERING_SCENE_PREVIEWS"),
            ("JOB_000096", "SCENES_RENDERED"),
        ):
            current = self._insert_queued_job(job_id)
            claim_generation_job(self.db, current)
            self.db.commit()
            update_generation_job_status(
                self.db, current, "RENDERING_SCENE_PREVIEWS", 20
            )
            self.db.commit()
            if final_preview_status == "SCENES_RENDERED":
                update_generation_job_status(
                    self.db, current, "SCENES_RENDERED", 30
                )
                self.db.commit()
            failed = fail_generation_job(
                self.db, current, "VIDEO_GENERATION_FAILED"
            )
            self.assertEqual(failed.status, "FAILED")
            self.db.commit()


class GenerationJobSchemaUpgradeTests(unittest.TestCase):
    def test_lifecycle_upgrade_preserves_rows_constraints_and_relationships(self):
        engine = create_engine("sqlite://")
        from sqlalchemy import event

        @event.listens_for(engine, "connect")
        def enable_foreign_keys(connection, _record):
            connection.execute("PRAGMA foreign_keys=ON")

        try:
            with engine.begin() as connection:
                connection.exec_driver_sql(
                    "CREATE TABLE students (student_id VARCHAR PRIMARY KEY)"
                )
                connection.exec_driver_sql(
                    "CREATE TABLE lessons (lesson_id VARCHAR PRIMARY KEY)"
                )
                connection.exec_driver_sql(
                    "CREATE TABLE video_plans (video_plan_id VARCHAR PRIMARY KEY)"
                )
                connection.exec_driver_sql(
                    "CREATE TABLE generation_jobs ("
                    "generation_job_id VARCHAR PRIMARY KEY, "
                    "student_id VARCHAR NOT NULL, lesson_id VARCHAR NOT NULL, "
                    "video_plan_id VARCHAR NULL, job_type VARCHAR NOT NULL, "
                    "status VARCHAR NOT NULL, progress_percent FLOAT NOT NULL, "
                    "error_message TEXT NULL DEFAULT 'legacy-default', started_at DATETIME NULL, "
                    "completed_at DATETIME NULL, created_at DATETIME NOT NULL, "
                    "updated_at DATETIME NOT NULL, "
                    "CHECK (job_type = 'VIDEO'), "
                    "CHECK (status IN ('QUEUED','PLANNING','GENERATING_AUDIO',"
                    "'RENDERING_SCENES','GENERATING_SUBTITLES','ASSEMBLING',"
                    "'COMPLETED','FAILED')), "
                    "CHECK (progress_percent >= 0 AND progress_percent <= 100), "
                    "FOREIGN KEY(student_id) REFERENCES students(student_id), "
                    "FOREIGN KEY(lesson_id) REFERENCES lessons(lesson_id), "
                    "FOREIGN KEY(video_plan_id) REFERENCES video_plans(video_plan_id))"
                )
                connection.exec_driver_sql(
                    "CREATE INDEX ix_jobs_student_lesson "
                    "ON generation_jobs(student_id, lesson_id)"
                )
                connection.exec_driver_sql(
                    "INSERT INTO students VALUES ('STU_000001')"
                )
                connection.exec_driver_sql(
                    "INSERT INTO lessons VALUES ('LES_000001')"
                )
                connection.exec_driver_sql(
                    "INSERT INTO video_plans VALUES ('VPL_000001')"
                )
                connection.exec_driver_sql(
                    "INSERT INTO generation_jobs VALUES ("
                    "'JOB_000321','STU_000001','LES_000001','VPL_000001','VIDEO','QUEUED',"
                    "0,NULL,NULL,NULL,'2026-01-01 00:00:00','2026-01-01 00:00:00')"
                )

            Base.metadata.create_all(engine)
            _upgrade_generation_job_schema(engine)
            _upgrade_generation_job_schema(engine)
            _upgrade_generation_job_status_schema(engine)
            _upgrade_generation_job_status_schema(engine)

            with Session(engine) as db:
                preserved = db.get(GenerationJob, "JOB_000321")
                self.assertIsNotNone(preserved)
                self.assertEqual(preserved.student_id, "STU_000001")
                self.assertEqual(preserved.lesson_id, "LES_000001")
                self.assertEqual(preserved.video_plan_id, "VPL_000001")
                self.assertEqual(preserved.status, "QUEUED")
                self.assertIsNone(preserved.requested_level)
                self.assertEqual(preserved.planning_recovery_count, 0)
            with engine.begin() as connection:
                connection.exec_driver_sql(
                    "UPDATE generation_jobs SET status='RENDERING_SCENE_PREVIEWS' "
                    "WHERE generation_job_id='JOB_000321'"
                )
                connection.exec_driver_sql(
                    "UPDATE generation_jobs SET status='SCENES_RENDERED' "
                    "WHERE generation_job_id='JOB_000321'"
                )
                connection.exec_driver_sql(
                    "UPDATE generation_jobs SET planning_recovery_count=1 "
                    "WHERE generation_job_id='JOB_000321'"
                )
                with self.assertRaises(IntegrityError):
                    connection.exec_driver_sql(
                        "UPDATE generation_jobs SET planning_recovery_count=2 "
                        "WHERE generation_job_id='JOB_000321'"
                    )
                with self.assertRaises(IntegrityError):
                    connection.exec_driver_sql(
                        "UPDATE generation_jobs SET status='NOT_A_STATUS' "
                        "WHERE generation_job_id='JOB_000321'"
                    )
            with engine.connect() as connection:
                self.assertEqual(
                    connection.exec_driver_sql(
                        "SELECT generation_job_id,student_id,lesson_id,video_plan_id,status,planning_recovery_count "
                        "FROM generation_jobs"
                    ).one(),
                    ("JOB_000321", "STU_000001", "LES_000001", "VPL_000001", "SCENES_RENDERED", 1),
                )
                self.assertEqual(
                    connection.exec_driver_sql("PRAGMA foreign_key_check").all(), []
                )
                info = connection.exec_driver_sql(
                    "PRAGMA table_info(generation_jobs)"
                ).all()
                self.assertEqual(
                    next(column[4] for column in info if column[1] == "error_message"),
                    "'legacy-default'",
                )
                schema_sql = connection.exec_driver_sql(
                    "SELECT sql FROM sqlite_master WHERE type='table' AND name='generation_jobs'"
                ).scalar_one()
                self.assertIn("job_type = 'VIDEO'", schema_sql)
                self.assertIn("progress_percent >= 0 AND progress_percent <= 100", schema_sql)
                self.assertIn("planning_recovery_count IN (0, 1)", schema_sql)
                self.assertIn(
                    "ix_jobs_student_lesson",
                    [row[0] for row in connection.exec_driver_sql(
                        "SELECT name FROM sqlite_master WHERE type='index'"
                    )],
                )
                foreign_keys = connection.exec_driver_sql(
                    "PRAGMA foreign_key_list(generation_jobs)"
                ).all()
                self.assertEqual(len(foreign_keys), 3)
        finally:
            engine.dispose()


if __name__ == "__main__":
    unittest.main()
