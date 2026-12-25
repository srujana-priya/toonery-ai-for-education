"""Planning-only worker tests; provider planning is mocked at its boundary."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import BackgroundTasks
from sqlalchemy import create_engine, select, func
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.ai.gemini_client import GeminiAPIError
from backend.ai.groq_client import GroqAPIError
from backend.ai.video_planner import VideoPlanOutputError
from backend.video.synchronization_stage import SynchronizationStageError
from backend.video.assembly_stage import AssemblyStageError
from backend.database.models import (
    Base,
    GenerationJob,
    Lesson,
    Student,
    VideoPlan,
    VideoScene,
)
from backend.jobs.generation_job import (
    MAX_PLANNING_RECOVERIES,
    _serialized_worker_lock,
    _run_video_generation_job_step,
    run_video_generation_job,
)
from backend.video.scene_preview import FileLockTimeout, _job_file_lock
from backend.schemas.video import VideoGenerationRequest


def _content(level: int) -> dict:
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


def _validated_plan(student_id: str, lesson_id: str) -> dict:
    return {
        "video_plan_id": "VPL_000101",
        "lesson_id": lesson_id,
        "student_id": student_id,
        "title": "Stacks Explained",
        "scenes": [{
            "scene_id": "SCN_000101",
            "sequence_number": 1,
            "purpose": "Introduce the stack.",
            "narration": "A stack follows last in, first out.",
            "visuals": [{
                "operation": "CREATE",
                "primitive": {
                    "type": "TEXT", "id": "stack_intro", "data": {"text": "LIFO"},
                    "target": None, "position": {}, "style": {},
                    "animation": {"kind": "FADE_IN"}, "duration": 0.5,
                },
            }],
            "beats": [{
                "narration": "A stack follows last in, first out.",
                "visual_start": 0, "visual_end": 1,
                "emphasis_start": 0, "emphasis_end": 0,
            }],
            "target_duration": 3.0,
            "transitions": [{"action": "RESET", "primitive_ids": []}],
            "emphasis": [],
        }],
        "status": "VALIDATED",
    }


class VideoPlanningWorkerTests(unittest.TestCase):
    def test_groq_planner_failure_uses_existing_safe_job_error_code(self):
        from backend.jobs.generation_job import _failure_code
        error = GroqAPIError(503, category="provider_temporary", fallback_eligible=True)
        self.assertEqual(_failure_code(error), "AI_GENERATION_FAILED")

    @staticmethod
    def _planner_diagnostic_fixture():
        return {
            "attempts": [
                {
                    "provider": "GROQ", "http_status": 400,
                    "category": "proposal_validation", "provider_code": None,
                    "provider_message": "Sanitized canonical validation failure.",
                    "request_id": "safe-request-id", "failure_stage": "GROQ_VALIDATION",
                    "retryable": False, "fallback_attempted": True,
                    "validation_issues": [{"rule_code": "PROPOSAL_SCHEMA_INVALID", "field": "scenes"}],
                },
                {
                    "provider": "GEMINI", "http_status": 503,
                    "category": "unavailable", "provider_code": "UNAVAILABLE",
                    "provider_message": "Sanitized provider failure.",
                    "request_id": "safe-fallback-id", "failure_stage": "GEMINI_REQUEST",
                    "retryable": True, "fallback_attempted": True,
                },
            ],
            "fallback_attempted": True,
        }

    def test_planning_failure_persists_job_correlated_diagnostics_without_public_leak(self):
        self._create_job()
        error = GroqAPIError(400, category="proposal_validation", fallback_eligible=False)
        error.video_planner_diagnostics = self._planner_diagnostic_fixture()

        with patch("backend.jobs.generation_job.create_video_plan", side_effect=error):
            _run_video_generation_job_step("JOB_000801")

        job = self._job()
        self.assertEqual(job.status, "FAILED")
        self.assertEqual(job.error_message, "AI_GENERATION_FAILED")
        diagnostic_path = Path(self.worker_lock_root.name) / "diagnostics" / "video_planner_failures.jsonl"
        record = json.loads(diagnostic_path.read_text(encoding="utf-8").splitlines()[0])
        self.assertEqual(record["job_id"], "JOB_000801")
        self.assertEqual(record["final_planner_failure_category"], "unavailable")
        self.assertEqual(
            [attempt["provider"] for attempt in record["planner_diagnostics"]["attempts"]],
            ["GROQ", "GEMINI"],
        )
        self.assertNotIn("video_planner_diagnostics", job.error_message)

    def test_diagnostic_write_failure_keeps_normal_safe_job_failure(self):
        self._create_job()
        error = GroqAPIError(400, category="invalid_request", fallback_eligible=False)
        error.video_planner_diagnostics = self._planner_diagnostic_fixture()

        with patch("backend.jobs.generation_job.create_video_plan", side_effect=error), patch(
            "backend.jobs.generation_job.persist_video_planner_diagnostics",
            side_effect=OSError("sensitive path-like details are not logged"),
        ):
            _run_video_generation_job_step("JOB_000801")

        job = self._job()
        self.assertEqual(job.status, "FAILED")
        self.assertEqual(job.error_message, "AI_GENERATION_FAILED")

    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.SessionLocal = sessionmaker(bind=self.engine, class_=Session, expire_on_commit=False)
        now = datetime.now(timezone.utc)
        with self.SessionLocal() as db:
            db.add_all([
                Student(
                    student_id="STU_000801", name="Worker Test", email="worker@example.test",
                    password_hash="unused", created_at=now, updated_at=now, is_active=True,
                ),
                Lesson(
                    lesson_id="LES_000801", student_id="STU_000801", learning_path_id=None,
                    topic="Stacks", title="Stacks", level=2, objective="Explain a stack.",
                    original_input="", notes=None, lesson_json=json.dumps(_content(2)),
                    status="GENERATED", created_at=now, updated_at=now,
                ),
                Lesson(
                    lesson_id="LES_000001", student_id=None, learning_path_id=None,
                    topic="Introduction to Data Structures", title="Introduction to Data Structures",
                    level=None, objective=None, original_input=None, notes=None, lesson_json=None,
                    status=None, created_at=now, updated_at=now,
                ),
            ])
            db.commit()
        self.db_factory_patch = patch(
            "backend.jobs.generation_job.get_db_session", side_effect=self.SessionLocal
        )
        self.db_factory_patch.start()
        self.worker_lock_root = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.settings_patch = patch(
            "backend.jobs.generation_job.get_settings",
            return_value=SimpleNamespace(generated_root=Path(self.worker_lock_root.name)),
        )
        self.settings_patch.start()
        self.preview_stage_patch = patch(
            "backend.jobs.generation_job.render_or_verify_scene_previews"
        )
        self.preview_stage_patch.start()

    def tearDown(self):
        self.preview_stage_patch.stop()
        self.settings_patch.stop()
        self.worker_lock_root.cleanup()
        self.db_factory_patch.stop()
        Base.metadata.drop_all(self.engine)
        self.engine.dispose()

    def _create_job(
        self, job_id: str = "JOB_000801", *, lesson_id: str = "LES_000801",
        requested_level: int | None = None,
    ) -> None:
        now = datetime.now(timezone.utc)
        with self.SessionLocal() as db:
            db.add(GenerationJob(
                generation_job_id=job_id,
                student_id="STU_000801",
                lesson_id=lesson_id,
                video_plan_id=None,
                requested_level=requested_level,
                job_type="VIDEO",
                status="QUEUED",
                progress_percent=0.0,
                error_message=None,
                started_at=None,
                completed_at=None,
                created_at=now,
                updated_at=now,
            ))
            db.commit()

    def _job(self, job_id: str = "JOB_000801") -> GenerationJob:
        with self.SessionLocal() as db:
            return db.get(GenerationJob, job_id)

    def _counts(self) -> tuple[int, int]:
        with self.SessionLocal() as db:
            return (
                db.scalar(select(func.count()).select_from(VideoPlan)),
                db.scalar(select(func.count()).select_from(VideoScene)),
            )

    def _advance_job(self, next_status: str, db=None) -> None:
        from backend.jobs.generation_job import update_generation_job_status

        if db is not None:
            job = db.get(GenerationJob, "JOB_000801")
            update_generation_job_status(
                db, job.generation_job_id, next_status, job.progress_percent
            )
            db.commit()
            return
        with self.SessionLocal() as db:
            job = db.get(GenerationJob, "JOB_000801")
            update_generation_job_status(
                db, job.generation_job_id, next_status, job.progress_percent
            )
            db.commit()

    def _complete_job_after_validation(self, _db, job_id: str) -> None:
        from sqlalchemy import update

        _db.execute(
            update(GenerationJob)
            .where(
                GenerationJob.generation_job_id == job_id,
                GenerationJob.status == "ASSEMBLING",
            )
            .values(status="COMPLETED", progress_percent=100.0,
                    completed_at=datetime.now(timezone.utc))
        )
        _db.commit()

    def test_valid_student_job_persists_plan_scenes_and_input_snapshot(self):
        self._create_job()
        provider_proposal = {
            "title": "Stacks Explained",
            "visual_style": "MODERN_MOTION_GRAPHICS",
            "pacing_preset": "DYNAMIC",
            "scenes": [{
                "purpose": "Introduce the stack.",
                "beats": [{
                    "narration": "A stack follows last in, first out.",
                    "visuals": [{"operation": "CREATE", "primitive": {
                        "type": "TEXT", "id": "stack_intro", "data": {"text": "LIFO"},
                        "target": None, "position": {}, "style": {},
                        "animation": {"kind": "FADE_IN"}, "duration": 0.5,
                    }}],
                    "emphasis": [],
                }],
                "target_duration": 3.0,
                "transitions": [{"action": "RESET", "primitive_ids": []}],
            }],
        }
        with patch(
            "backend.ai.video_planner.generate_groq_structured_content",
            return_value=provider_proposal,
        ) as provider, patch(
            "backend.video.scene_validator.generate_video_plan_id",
            return_value="VPL_000101",
        ), patch(
            "backend.video.scene_validator.generate_video_scene_id",
            return_value="SCN_000101",
        ):
            _run_video_generation_job_step("JOB_000801")

        provider.assert_called_once()
        self.assertIn('"level":2', provider.call_args.args[0])
        job = self._job()
        self.assertEqual(job.status, "RENDERING_SCENE_PREVIEWS")
        self.assertEqual(job.video_plan_id, "VPL_000101")
        self.assertEqual(self._counts(), (1, 1))
        with self.SessionLocal() as db:
            persisted = db.get(VideoPlan, "VPL_000101")
            snapshot = json.loads(persisted.plan_json)["input_snapshot"]
            self.assertEqual(snapshot, {"source_lesson_id": "LES_000801", "level": 2})
            self.assertEqual(json.loads(persisted.plan_json)["visual_style"], "MODERN_MOTION_GRAPHICS")
            self.assertEqual(json.loads(persisted.plan_json)["pacing_preset"], "DYNAMIC")
            self.assertEqual(persisted.status, "VALIDATED")
            scene = db.scalar(select(VideoScene))
            self.assertEqual(scene.video_plan_id, persisted.video_plan_id)
            self.assertEqual(scene.lesson_id, "LES_000801")
            self.assertEqual(scene.sequence_number, 1)
            self.assertEqual(scene.status, "VALIDATED")
            self.assertEqual(json.loads(scene.visual_json)[0]["operation"], "CREATE")
            self.assertEqual(json.loads(persisted.plan_json)["scenes"][0]["beats"][0]["narration"],
                             "A stack follows last in, first out.")

    def test_global_job_recovers_explicit_level_and_content_version(self):
        self._create_job(lesson_id="LES_000001", requested_level=1)
        plan = _validated_plan("STU_000801", "LES_000001")
        with patch("backend.jobs.generation_job.create_video_plan", return_value=plan) as planner:
            _run_video_generation_job_step("JOB_000801")

        args, kwargs = planner.call_args
        self.assertEqual(args[0]["level"], 1)
        self.assertEqual(kwargs, {
            "student_id": "STU_000801", "lesson_id": "LES_000001", "student_notes": None,
        })
        with self.SessionLocal() as db:
            persisted = db.get(VideoPlan, "VPL_000101")
            self.assertEqual(
                json.loads(persisted.plan_json)["input_snapshot"],
                {
                    "source_lesson_id": "LES_000001",
                    "level": 1,
                    "content_version": "global-lesson-content-v1",
                },
            )
        self.assertEqual(self._job().status, "RENDERING_SCENE_PREVIEWS")

    def test_invalid_plan_fails_without_advancing_to_preview_stage(self):
        self._create_job()
        with patch(
            "backend.jobs.generation_job.create_video_plan",
            side_effect=VideoPlanOutputError("invalid"),
        ):
            _run_video_generation_job_step("JOB_000801")

        job = self._job()
        self.assertEqual(job.status, "FAILED")
        self.assertEqual(job.error_message, "VALIDATION_FAILED")
        self.assertIsNone(job.video_plan_id)
        self.assertEqual(self._counts(), (0, 0))

    def test_renderer_unsupported_primitive_is_rejected_before_plan_persistence(self):
        self._create_job()
        plan = _validated_plan("STU_000801", "LES_000801")
        plan["scenes"][0]["visuals"][0]["primitive"]["type"] = "TREE"
        plan["scenes"][0]["visuals"][0]["primitive"]["data"] = {
            "root_id": "root", "nodes": [{
                "node_id": "root", "label": "root", "parent_id": None, "side": None,
            }],
        }
        with patch("backend.jobs.generation_job.create_video_plan", return_value=plan):
            _run_video_generation_job_step("JOB_000801")
        self.assertEqual(self._job().status, "FAILED")
        self.assertEqual(self._counts(), (0, 0))

    def test_planner_provider_error_is_persisted_as_safe_failure(self):
        self._create_job()
        with patch(
            "backend.jobs.generation_job.create_video_plan",
            side_effect=GeminiAPIError("provider detail must not be persisted"),
        ):
            _run_video_generation_job_step("JOB_000801")

        job = self._job()
        self.assertEqual(job.status, "FAILED")
        self.assertEqual(job.error_message, "AI_GENERATION_FAILED")
        self.assertNotIn("provider detail", job.error_message)
        self.assertEqual(self._counts(), (0, 0))

    def test_worker_logs_allowlisted_planner_diagnostics_but_keeps_public_error_code(self):
        self._create_job()
        error = GeminiAPIError("must not be logged")
        error.video_planner_diagnostics = {
            "attempts": [{
                "provider": "GROQ", "http_status": 400, "category": "invalid_request",
                "provider_code": "bad_request", "provider_message": "request rejected",
                "request_id": "req-safe", "failure_stage": "GROQ_REQUEST",
                "retryable": False, "fallback_attempted": False,
            }],
            "fallback_attempted": False,
        }
        error.video_planner_diagnostics["attempts"].append({
            "provider": "GROQ", "http_status": 200, "category": "proposal_validation",
            "provider_code": None, "provider_message": "canonical checks failed",
            "request_id": None, "failure_stage": "GROQ_VALIDATION", "retryable": False,
            "fallback_attempted": True,
            "validation_issues": [{
                "rule_code": "BEAT_TIMED_ACTION_COUNT",
                "field": "scenes[0].beats[1]", "scene_index": 0,
            }],
        })
        with patch("backend.jobs.generation_job.create_video_plan", side_effect=error), \
             self.assertLogs("backend.jobs.generation_job", level="ERROR") as captured:
            _run_video_generation_job_step("JOB_000801")

        combined = "\n".join(captured.output)
        self.assertIn('"failure_stage":"GROQ_REQUEST"', combined)
        self.assertIn('"http_status":400', combined)
        self.assertIn('"rule_code":"BEAT_TIMED_ACTION_COUNT"', combined)
        self.assertIn('"field":"scenes[0].beats[1]"', combined)
        self.assertNotIn("must not be logged", combined)
        job = self._job()
        self.assertEqual(job.status, "FAILED")
        self.assertEqual(job.error_message, "AI_GENERATION_FAILED")
        self.assertEqual(self._counts(), (0, 0))

    def test_scene_persistence_failure_rolls_back_plan_and_scene_rows(self):
        self._create_job()
        plan = _validated_plan("STU_000801", "LES_000801")
        with patch("backend.jobs.generation_job.create_video_plan", return_value=plan), patch(
            "backend.jobs.generation_job.repositories.create_video_scene",
            side_effect=SQLAlchemyError("sensitive database detail"),
        ):
            _run_video_generation_job_step("JOB_000801")

        job = self._job()
        self.assertEqual(job.status, "FAILED")
        self.assertEqual(job.error_message, "DATABASE_ERROR")
        self.assertIsNone(job.video_plan_id)
        self.assertEqual(self._counts(), (0, 0))

    def test_commit_failure_rolls_back_plan_and_scene_rows(self):
        self._create_job()
        plan = _validated_plan("STU_000801", "LES_000801")
        worker_db = self.SessionLocal()
        original_commit = worker_db.commit
        commit_count = 0

        def fail_plan_commit():
            nonlocal commit_count
            commit_count += 1
            if commit_count == 2:
                raise SQLAlchemyError("commit detail must not be persisted")
            original_commit()

        worker_db.commit = fail_plan_commit
        with patch("backend.jobs.generation_job.create_video_plan", return_value=plan), patch(
            "backend.jobs.generation_job.get_db_session",
            side_effect=[worker_db, self.SessionLocal()],
        ):
            _run_video_generation_job_step("JOB_000801")

        job = self._job()
        self.assertEqual(job.status, "FAILED")
        self.assertEqual(job.error_message, "DATABASE_ERROR")
        self.assertIsNone(job.video_plan_id)
        self.assertEqual(self._counts(), (0, 0))

    def test_planner_identity_mismatch_fails_without_persistence(self):
        self._create_job()
        plan = _validated_plan("STU_000802", "LES_000801")
        with patch("backend.jobs.generation_job.create_video_plan", return_value=plan):
            run_video_generation_job("JOB_000801")

        job = self._job()
        self.assertEqual(job.status, "FAILED")
        self.assertEqual(job.error_message, "VALIDATION_FAILED")
        self.assertIsNone(job.video_plan_id)
        self.assertEqual(self._counts(), (0, 0))

    def test_duplicate_invocation_does_not_regenerate_plan_or_scenes(self):
        self._create_job()
        plan = _validated_plan("STU_000801", "LES_000801")
        with patch("backend.jobs.generation_job.create_video_plan", return_value=plan) as planner:
            _run_video_generation_job_step("JOB_000801")
            _run_video_generation_job_step("JOB_000801")

        planner.assert_called_once()
        self.assertEqual(self._counts(), (1, 1))
        self.assertEqual(self._job().status, "RENDERING_SCENE_PREVIEWS")

    def test_malformed_persisted_lesson_input_fails_before_planner(self):
        self._create_job()
        with self.SessionLocal() as db:
            lesson = db.get(Lesson, "LES_000801")
            lesson.lesson_json = "{broken"
            db.commit()

        with patch("backend.jobs.generation_job.create_video_plan") as planner:
            _run_video_generation_job_step("JOB_000801")

        planner.assert_not_called()
        job = self._job()
        self.assertEqual(job.status, "FAILED")
        self.assertEqual(job.error_message, "VIDEO_INPUT_UNAVAILABLE")
        self.assertEqual(self._counts(), (0, 0))

    def test_rendering_scenes_dispatches_to_audio_duration_stage_without_planning(self):
        self._create_job()
        with self.SessionLocal() as db:
            db.get(GenerationJob, "JOB_000801").status = "RENDERING_SCENES"
            db.commit()
        with patch("backend.jobs.generation_job.create_video_plan") as planner, patch(
            "backend.jobs.generation_job.render_or_verify_audio_duration_scenes"
        ) as render_stage:
            _run_video_generation_job_step("JOB_000801")
        planner.assert_not_called()
        render_stage.assert_called_once()
        self.assertEqual(self._job().status, "RENDERING_SCENES")

    def test_generating_subtitles_dispatches_to_subtitle_stage_without_planning(self):
        self._create_job()
        with self.SessionLocal() as db:
            db.get(GenerationJob, "JOB_000801").status = "GENERATING_SUBTITLES"
            db.commit()
        with patch("backend.jobs.generation_job.create_video_plan") as planner, patch(
            "backend.jobs.generation_job.generate_or_verify_scene_subtitles"
        ) as subtitle_stage:
            _run_video_generation_job_step("JOB_000801")
        planner.assert_not_called()
        subtitle_stage.assert_called_once()
        self.assertEqual(self._job().status, "GENERATING_SUBTITLES")

    def test_subtitle_stage_failure_records_safe_failed_job(self):
        self._create_job()
        with self.SessionLocal() as db:
            db.get(GenerationJob, "JOB_000801").status = "GENERATING_SUBTITLES"
            db.commit()
        from backend.video.subtitle_stage import SubtitleStageError
        with patch("backend.jobs.generation_job.generate_or_verify_scene_subtitles",
                   side_effect=SubtitleStageError("details must not reach job/API")):
            run_video_generation_job("JOB_000801")
        self.assertEqual(self._job().status, "FAILED")
        self.assertEqual(self._job().error_message, "VIDEO_GENERATION_FAILED")

    def test_assembling_dispatches_sync_assembly_then_validation(self):
        self._create_job()
        with self.SessionLocal() as db:
            job = db.get(GenerationJob, "JOB_000801")
            job.status = "ASSEMBLING"
            db.commit()
        order = []
        with patch("backend.jobs.generation_job.synchronize_or_verify_video_job",
                   side_effect=lambda *_: order.append("sync")) as sync_stage, \
             patch("backend.jobs.generation_job.assemble_or_verify_video_job",
                   side_effect=lambda *_: order.append("assembly")) as assembly_stage, \
             patch("backend.jobs.generation_job.validate_and_complete_video_job",
                   side_effect=lambda *_: order.append("validation")) as validation_stage:
            _run_video_generation_job_step("JOB_000801")
            _run_video_generation_job_step("JOB_000801")
        self.assertEqual(sync_stage.call_count, 2)
        self.assertEqual(assembly_stage.call_count, 2)
        self.assertEqual(validation_stage.call_count, 2)
        self.assertEqual(order, ["sync", "assembly", "validation"] * 2)
        self.assertEqual(sync_stage.call_args.args[1], "JOB_000801")
        self.assertEqual(assembly_stage.call_args.args[1], "JOB_000801")
        self.assertEqual(self._job().status, "ASSEMBLING")

    def test_synchronization_failure_uses_existing_safe_job_failure(self):
        self._create_job()
        with self.SessionLocal() as db:
            job = db.get(GenerationJob, "JOB_000801")
            job.status = "ASSEMBLING"
            db.commit()
        with patch(
            "backend.jobs.generation_job.synchronize_or_verify_video_job",
            side_effect=SynchronizationStageError("sanitized test failure"),
        ):
            run_video_generation_job("JOB_000801")
        self.assertEqual(self._job().status, "FAILED")
        self.assertEqual(self._job().error_message, "VIDEO_GENERATION_FAILED")

    def test_assembly_failure_uses_existing_safe_job_failure(self):
        self._create_job()
        with self.SessionLocal() as db:
            job = db.get(GenerationJob, "JOB_000801")
            job.status = "ASSEMBLING"
            db.commit()
        with patch("backend.jobs.generation_job.synchronize_or_verify_video_job"), \
             patch("backend.jobs.generation_job.assemble_or_verify_video_job",
                   side_effect=AssemblyStageError("private detail must not reach API")):
            run_video_generation_job("JOB_000801")
        self.assertEqual(self._job().status, "FAILED")
        self.assertEqual(self._job().error_message, "VIDEO_GENERATION_FAILED")

    def test_final_validation_failure_uses_safe_failure_without_completion(self):
        self._create_job()
        with self.SessionLocal() as db:
            job = db.get(GenerationJob, "JOB_000801")
            job.status = "ASSEMBLING"
            db.commit()
        from backend.video.final_validation_stage import FinalVideoValidationError
        with patch("backend.jobs.generation_job.synchronize_or_verify_video_job"), \
             patch("backend.jobs.generation_job.assemble_or_verify_video_job"), \
             patch("backend.jobs.generation_job.validate_and_complete_video_job",
                   side_effect=FinalVideoValidationError("private probe details")):
            run_video_generation_job("JOB_000801")
        self.assertEqual(self._job().status, "FAILED")
        self.assertEqual(self._job().error_message, "VIDEO_GENERATION_FAILED")

    def test_resumed_checkpoint_continues_in_order_without_replanning(self):
        self._create_job()
        with self.SessionLocal() as db:
            db.get(GenerationJob, "JOB_000801").status = "SCENES_RENDERED"
            db.commit()
        order = []

        def audio(_db, _job_id):
            order.append("audio")
            self._advance_job("RENDERING_SCENES", _db)

        def render(_db, _job_id):
            order.append("render")
            self._advance_job("GENERATING_SUBTITLES", _db)

        def subtitles(_db, _job_id):
            order.append("subtitles")
            self._advance_job("ASSEMBLING", _db)

        with patch("backend.jobs.generation_job.create_video_plan") as planner, \
             patch("backend.jobs.generation_job.render_or_verify_scene_previews") as preview, \
             patch("backend.jobs.generation_job.generate_or_verify_scene_audio", side_effect=audio), \
             patch("backend.jobs.generation_job.render_or_verify_audio_duration_scenes", side_effect=render), \
             patch("backend.jobs.generation_job.generate_or_verify_scene_subtitles", side_effect=subtitles), \
             patch("backend.jobs.generation_job.synchronize_or_verify_video_job",
                   side_effect=lambda *_: order.append("synchronize")), \
             patch("backend.jobs.generation_job.assemble_or_verify_video_job",
                   side_effect=lambda *_: order.append("assemble")), \
             patch("backend.jobs.generation_job.validate_and_complete_video_job",
                   side_effect=lambda db, job_id: (order.append("validate"),
                                                   self._complete_job_after_validation(db, job_id))):
            run_video_generation_job("JOB_000801")

        planner.assert_not_called()
        preview.assert_called_once()
        self.assertEqual(
            order,
            ["audio", "render", "subtitles", "synchronize", "assemble", "validate"],
        )
        self.assertEqual(self._job().status, "COMPLETED")

    def test_video_api_route_schedules_worker_through_all_checkpoints(self):
        from backend.api.videos import create_video_request
        from backend.jobs import generation_job
        from backend.jobs.generation_job import update_generation_job_status

        order = []

        def advance(db, job_id, status):
            order.append(status)
            update_generation_job_status(
                db, job_id, status, db.get(GenerationJob, job_id).progress_percent
            )
            db.commit()

        def preview(db, job_id):
            order.append("preview")
            advance(db, job_id, "SCENES_RENDERED")

        def audio(db, job_id):
            advance(db, job_id, "RENDERING_SCENES")

        def render(db, job_id):
            advance(db, job_id, "GENERATING_SUBTITLES")

        def subtitles(db, job_id):
            advance(db, job_id, "ASSEMBLING")

        def final_validation(db, job_id):
            order.append("final_validation")
            self._complete_job_after_validation(db, job_id)

        def planner(*_args, **_kwargs):
            order.append("planning")
            return _validated_plan("STU_000801", "LES_000801")

        with self.SessionLocal() as request_db, \
             patch("backend.services.video_service.generate_generation_job_id",
                   return_value="JOB_000801"), \
             patch("backend.jobs.generation_job.create_video_plan", side_effect=planner), \
             patch("backend.jobs.generation_job.render_or_verify_scene_previews", side_effect=preview), \
             patch("backend.jobs.generation_job.generate_or_verify_scene_audio", side_effect=audio), \
             patch("backend.jobs.generation_job.render_or_verify_audio_duration_scenes", side_effect=render), \
             patch("backend.jobs.generation_job.generate_or_verify_scene_subtitles", side_effect=subtitles), \
             patch("backend.jobs.generation_job.synchronize_or_verify_video_job",
                   side_effect=lambda *_: order.append("synchronize")), \
             patch("backend.jobs.generation_job.assemble_or_verify_video_job",
                   side_effect=lambda *_: order.append("assembly")), \
             patch("backend.jobs.generation_job.validate_and_complete_video_job",
                   side_effect=final_validation):
            tasks = BackgroundTasks()
            response = create_video_request(
                "LES_000801", tasks, VideoGenerationRequest(level=2),
                request_db, "STU_000801",
            )
            self.assertEqual(response["data"]["status"], "QUEUED")
            self.assertEqual(len(tasks.tasks), 1)
            self.assertIs(tasks.tasks[0].func, generation_job.run_video_generation_job)
            tasks.tasks[0].func(*tasks.tasks[0].args, **tasks.tasks[0].kwargs)

        self.assertEqual(self._job().status, "COMPLETED")
        self.assertEqual(order, [
            "planning", "preview", "SCENES_RENDERED", "RENDERING_SCENES",
            "GENERATING_SUBTITLES", "ASSEMBLING", "synchronize", "assembly",
            "final_validation",
        ])

    def test_duplicate_concurrent_worker_invocation_is_serialized_per_job(self):
        self._create_job()
        with self.SessionLocal() as db:
            db.get(GenerationJob, "JOB_000801").status = "ASSEMBLING"
            db.commit()

        entered_sync = threading.Event()
        release_sync = threading.Event()
        second_started = threading.Event()
        errors = []
        sync_calls = []

        def sync(_db, _job_id):
            sync_calls.append("sync")
            entered_sync.set()
            if not release_sync.wait(5):
                raise AssertionError("test synchronization gate timed out")

        def invoke(second=False):
            try:
                if second:
                    second_started.set()
                run_video_generation_job("JOB_000801")
            except Exception as exc:  # test thread must relay failures
                errors.append(exc)

        with patch("backend.jobs.generation_job.synchronize_or_verify_video_job", side_effect=sync), \
             patch("backend.jobs.generation_job.assemble_or_verify_video_job") as assembly, \
             patch("backend.jobs.generation_job.validate_and_complete_video_job",
                   side_effect=self._complete_job_after_validation):
            first = threading.Thread(target=invoke, daemon=True)
            second = threading.Thread(target=lambda: invoke(second=True), daemon=True)
            first.start()
            self.assertTrue(entered_sync.wait(3), "first worker did not enter synchronization")
            second.start()
            self.assertTrue(second_started.wait(3), "second worker did not start")
            release_sync.set()
            first.join(5)
            second.join(5)

        self.assertFalse(first.is_alive(), "first worker did not finish")
        self.assertFalse(second.is_alive(), "second worker did not finish")
        self.assertEqual(errors, [])
        self.assertEqual(sync_calls, ["sync"])
        assembly.assert_called_once()
        self.assertEqual(self._job().status, "COMPLETED")

    def test_terminal_job_does_not_dispatch_another_step(self):
        for job_id, status in (("JOB_000801", "FAILED"), ("JOB_000802", "COMPLETED")):
            with self.subTest(status=status):
                self._create_job(job_id)
                with self.SessionLocal() as db:
                    job = db.get(GenerationJob, job_id)
                    job.status = status
                    job.error_message = "VIDEO_GENERATION_FAILED" if status == "FAILED" else None
                    job.completed_at = datetime.now(timezone.utc) if status == "COMPLETED" else None
                    db.commit()
                with patch("backend.jobs.generation_job._run_video_generation_job_step") as step:
                    run_video_generation_job(job_id)
                step.assert_not_called()
                self.assertEqual(self._job(job_id).status, status)

    def test_planless_planning_claim_recovers_once_and_continues(self):
        self._create_job()
        with self.SessionLocal() as db:
            job = db.get(GenerationJob, "JOB_000801")
            job.status = "PLANNING"
            job.started_at = datetime.now(timezone.utc)
            db.commit()

        order = []

        def preview(db, job_id):
            order.append("preview")
            self._advance_job("SCENES_RENDERED", db)

        def audio(db, job_id):
            order.append("audio")
            self._advance_job("RENDERING_SCENES", db)

        def render(db, job_id):
            order.append("render")
            self._advance_job("GENERATING_SUBTITLES", db)

        def subtitles(db, job_id):
            order.append("subtitles")
            self._advance_job("ASSEMBLING", db)

        with patch("backend.jobs.generation_job.create_video_plan",
                   return_value=_validated_plan("STU_000801", "LES_000801")) as planner, \
             patch("backend.jobs.generation_job.render_or_verify_scene_previews", side_effect=preview), \
             patch("backend.jobs.generation_job.generate_or_verify_scene_audio", side_effect=audio), \
             patch("backend.jobs.generation_job.render_or_verify_audio_duration_scenes", side_effect=render), \
             patch("backend.jobs.generation_job.generate_or_verify_scene_subtitles", side_effect=subtitles), \
             patch("backend.jobs.generation_job.synchronize_or_verify_video_job",
                   side_effect=lambda *_: order.append("synchronize")), \
             patch("backend.jobs.generation_job.assemble_or_verify_video_job",
                   side_effect=lambda *_: order.append("assemble")), \
             patch("backend.jobs.generation_job.validate_and_complete_video_job",
                   side_effect=lambda db, job_id: (
                       order.append("validate"), self._complete_job_after_validation(db, job_id)
                   )):
            run_video_generation_job("JOB_000801")
            run_video_generation_job("JOB_000801")

        planner.assert_called_once()
        self.assertEqual(self._job().status, "COMPLETED")
        self.assertEqual(self._job().planning_recovery_count, 1)
        self.assertEqual(order, [
            "preview", "audio", "render", "subtitles", "synchronize", "assemble", "validate",
        ])
        owner = Path(self.worker_lock_root.name) / ".video-worker-locks" / "JOB_000801.owner.json"
        metadata = json.loads(owner.read_text(encoding="utf-8"))
        self.assertNotIn("planning_recoveries", metadata)
        self.assertEqual(len(metadata["execution_id"]), 32)
        self.assertIsInstance(metadata["process_id"], int)

    def test_repeated_stale_planning_claim_fails_after_recovery_limit(self):
        self._create_job()
        with self.SessionLocal() as db:
            job = db.get(GenerationJob, "JOB_000801")
            job.status = "PLANNING"
            job.planning_recovery_count = MAX_PLANNING_RECOVERIES
            db.commit()

        with patch("backend.jobs.generation_job.create_video_plan") as planner:
            run_video_generation_job("JOB_000801")

        planner.assert_not_called()
        self.assertEqual(self._job().status, "FAILED")
        self.assertEqual(self._job().error_message, "VIDEO_GENERATION_FAILED")
        self.assertEqual(self._job().planning_recovery_count, MAX_PLANNING_RECOVERIES)

    def test_corrupted_owner_marker_fails_planning_recovery_closed(self):
        self._create_job()
        with self.SessionLocal() as db:
            db.get(GenerationJob, "JOB_000801").status = "PLANNING"
            db.commit()
        owner_dir = Path(self.worker_lock_root.name) / ".video-worker-locks"
        owner_dir.mkdir(parents=True, exist_ok=True)
        (owner_dir / "JOB_000801.owner.json").write_text("{broken", encoding="utf-8")

        with patch("backend.jobs.generation_job.create_video_plan") as planner:
            run_video_generation_job("JOB_000801")

        planner.assert_not_called()
        self.assertEqual(self._job().status, "FAILED")
        self.assertEqual(self._job().planning_recovery_count, 0)

    def test_legacy_sidecar_recovery_count_is_honored_during_migration(self):
        self._create_job()
        with self.SessionLocal() as db:
            db.get(GenerationJob, "JOB_000801").status = "PLANNING"
            db.commit()
        owner_dir = Path(self.worker_lock_root.name) / ".video-worker-locks"
        owner_dir.mkdir(parents=True, exist_ok=True)
        (owner_dir / "JOB_000801.owner.json").write_text(json.dumps({
            "execution_id": "a" * 32,
            "previous_execution_id": None,
            "process_id": 123,
            "started_at": "prior execution marker",
            "planning_recoveries": 1,
        }), encoding="utf-8")

        with patch("backend.jobs.generation_job.create_video_plan") as planner:
            run_video_generation_job("JOB_000801")

        planner.assert_not_called()
        self.assertEqual(self._job().status, "FAILED")
        self.assertEqual(self._job().planning_recovery_count, 0)

    def test_missing_owner_marker_does_not_reset_durable_recovery_count(self):
        self._create_job()
        with self.SessionLocal() as db:
            job = db.get(GenerationJob, "JOB_000801")
            job.status = "PLANNING"
            job.planning_recovery_count = MAX_PLANNING_RECOVERIES
            db.commit()

        with patch("backend.jobs.generation_job.create_video_plan") as planner:
            run_video_generation_job("JOB_000801")

        planner.assert_not_called()
        self.assertEqual(self._job().status, "FAILED")
        self.assertEqual(self._job().planning_recovery_count, MAX_PLANNING_RECOVERIES)

    def test_deleting_lock_directory_does_not_reset_recovery_limit(self):
        self._create_job()
        owner_dir = Path(self.worker_lock_root.name) / ".video-worker-locks"
        owner_dir.mkdir(parents=True, exist_ok=True)
        (owner_dir / "JOB_000801.owner.json").write_text(json.dumps({
            "execution_id": "a" * 32,
            "previous_execution_id": None,
            "process_id": 123,
            "started_at": "previous execution marker",
        }), encoding="utf-8")
        with self.SessionLocal() as db:
            job = db.get(GenerationJob, "JOB_000801")
            job.status = "PLANNING"
            job.planning_recovery_count = MAX_PLANNING_RECOVERIES
            db.commit()
        (owner_dir / "JOB_000801.owner.json").unlink()
        (owner_dir / "JOB_000801.lock").unlink(missing_ok=True)
        owner_dir.rmdir()

        with patch("backend.jobs.generation_job.create_video_plan") as planner:
            run_video_generation_job("JOB_000801")

        planner.assert_not_called()
        self.assertEqual(self._job().status, "FAILED")
        self.assertEqual(self._job().planning_recovery_count, MAX_PLANNING_RECOVERIES)

    def test_live_worker_prevents_concurrent_planning_recovery(self):
        from backend.jobs import generation_job

        self._create_job()
        with self.SessionLocal() as db:
            db.get(GenerationJob, "JOB_000801").status = "PLANNING"
            db.commit()
        entered = threading.Event()
        release = threading.Event()
        step_calls = []

        def hold_planning_checkpoint(job_id):
            step_calls.append(job_id)
            with self.SessionLocal() as db:
                job = db.get(GenerationJob, job_id)
                job.status = "PLANNING"
                db.commit()
            entered.set()
            if not release.wait(3):
                raise AssertionError("planning recovery test gate timed out")
            with self.SessionLocal() as db:
                job = db.get(GenerationJob, job_id)
                job.status = "FAILED"
                job.error_message = "VIDEO_GENERATION_FAILED"
                job.completed_at = datetime.now(timezone.utc)
                db.commit()

        with patch.object(generation_job, "WORKER_LOCK_WAIT_SECONDS", 0.05), \
             patch.object(generation_job, "_run_video_generation_job_step",
                          side_effect=hold_planning_checkpoint):
            first = threading.Thread(
                target=run_video_generation_job, args=("JOB_000801",), daemon=True
            )
            first.start()
            self.assertTrue(entered.wait(2), "first worker did not reach planning")
            run_video_generation_job("JOB_000801")
            self.assertEqual(self._job().status, "PLANNING")
            self.assertEqual(self._job().planning_recovery_count, 1)
            release.set()
            first.join(3)

        self.assertFalse(first.is_alive())
        self.assertEqual(step_calls, ["JOB_000801"])
        self.assertEqual(self._job().status, "FAILED")
        self.assertEqual(self._job().planning_recovery_count, 1)

    def test_live_worker_lock_prevents_same_process_takeover(self):
        self._create_job()
        with self.SessionLocal() as db:
            db.get(GenerationJob, "JOB_000801").status = "ASSEMBLING"
            db.commit()
        entered = threading.Event()
        release = threading.Event()

        def hold_worker_lock(_db, _job_id):
            entered.set()
            if not release.wait(3):
                raise AssertionError("worker test gate timed out")

        with patch("backend.jobs.generation_job.WORKER_LOCK_WAIT_SECONDS", 0.05), \
             patch("backend.jobs.generation_job.synchronize_or_verify_video_job",
                   side_effect=hold_worker_lock), \
             patch("backend.jobs.generation_job.assemble_or_verify_video_job") as assembly, \
             patch("backend.jobs.generation_job.validate_and_complete_video_job",
                   side_effect=self._complete_job_after_validation):
            first = threading.Thread(target=run_video_generation_job, args=("JOB_000801",), daemon=True)
            first.start()
            self.assertTrue(entered.wait(2), "first worker did not acquire ownership")
            run_video_generation_job("JOB_000801")
            self.assertEqual(self._job().status, "ASSEMBLING")
            release.set()
            first.join(3)

        self.assertFalse(first.is_alive())
        assembly.assert_called_once()
        self.assertEqual(self._job().status, "COMPLETED")

    def test_unexpected_exception_with_owned_job_records_safe_failure(self):
        self._create_job()
        with patch("backend.jobs.generation_job._run_video_generation_job_step",
                   side_effect=RuntimeError("private traceback text")):
            run_video_generation_job("JOB_000801")
        self.assertEqual(self._job().status, "FAILED")
        self.assertEqual(self._job().error_message, "VIDEO_GENERATION_FAILED")

    def test_lock_acquisition_error_without_ownership_preserves_status(self):
        self._create_job()
        with patch("backend.jobs.generation_job.get_settings",
                   side_effect=OSError("private filesystem detail")):
            run_video_generation_job("JOB_000801")
        self.assertEqual(self._job().status, "QUEUED")
        self.assertIsNone(self._job().error_message)

    def test_status_read_failure_does_not_mark_job_failed(self):
        self._create_job()
        with patch("backend.jobs.generation_job.get_db_session",
                   side_effect=SQLAlchemyError("database read unavailable")):
            run_video_generation_job("JOB_000801")
        self.assertEqual(self._job().status, "QUEUED")
        self.assertIsNone(self._job().error_message)

    def test_step_checkpoint_read_failure_preserves_job_status(self):
        from backend.jobs import generation_job

        self._create_job()
        real_job = generation_job._job
        reads = 0

        def fail_worker_step_read(db, generation_job_id):
            nonlocal reads
            reads += 1
            # Initial PLANNING check and loop checkpoint succeed; the step's
            # own fresh checkpoint read then encounters the transient failure.
            if reads == 3:
                raise SQLAlchemyError("database read unavailable")
            return real_job(db, generation_job_id)

        with patch.object(generation_job, "_job", side_effect=fail_worker_step_read):
            run_video_generation_job("JOB_000801")

        self.assertEqual(reads, 3)
        self.assertEqual(self._job().status, "QUEUED")
        self.assertIsNone(self._job().error_message)

    def test_worker_thread_and_file_lock_share_one_wait_deadline(self):
        from contextlib import contextmanager
        from backend.jobs import generation_job

        lock_path = Path(self.worker_lock_root.name) / ".video-worker-locks" / "bounded.lock"
        key = str(lock_path.resolve())
        requested_timeouts = []

        class SlowThreadLock:
            def acquire(self, timeout=None):
                time.sleep(0.08)
                return True

            def release(self):
                return None

        @contextmanager
        def contend_for_file_lock(_path, *, timeout_seconds=None):
            requested_timeouts.append(timeout_seconds)
            raise FileLockTimeout("mock contention")
            yield

        with (
            patch.dict(generation_job._WORKER_LOCKS, {key: (SlowThreadLock(), 0)}),
            patch.object(generation_job, "WORKER_LOCK_WAIT_SECONDS", 0.20),
            patch.object(generation_job, "_job_file_lock", contend_for_file_lock),
        ):
            with self.assertRaises(generation_job._WorkerLockBusy):
                with _serialized_worker_lock(lock_path):
                    self.fail("contended worker lock unexpectedly acquired")

        self.assertEqual(len(requested_timeouts), 1)
        self.assertGreater(requested_timeouts[0], 0)
        self.assertLess(requested_timeouts[0], 0.15)

    def test_owned_no_progress_boundary_records_safe_failure(self):
        self._create_job()
        with self.SessionLocal() as db:
            job = db.get(GenerationJob, "JOB_000801")
            job.status = "GENERATING_AUDIO"
            db.commit()
        with patch("backend.jobs.generation_job._run_video_generation_job_step"):
            run_video_generation_job("JOB_000801")
        self.assertEqual(self._job().status, "FAILED")
        self.assertEqual(self._job().error_message, "VIDEO_GENERATION_FAILED")

    def test_worker_lock_is_released_when_body_raises(self):
        lock_path = Path(self.worker_lock_root.name) / ".video-worker-locks" / "exception.lock"
        with self.assertRaisesRegex(RuntimeError, "test exception"):
            with _serialized_worker_lock(lock_path):
                raise RuntimeError("test exception")
        with _serialized_worker_lock(lock_path):
            self.assertTrue(lock_path.exists())

    @unittest.skipUnless(sys.platform == "win32", "Windows msvcrt lock behavior only")
    def test_windows_cross_process_lock_wait_is_bounded_and_released_after_exit(self):
        lock_path = Path(self.worker_lock_root.name) / "cross-process.lock"
        ready_path = Path(self.worker_lock_root.name) / "lock-ready"
        child = """
import sys, time
from pathlib import Path
from backend.video.scene_preview import _job_file_lock
with _job_file_lock(Path(sys.argv[1])):
    Path(sys.argv[2]).write_text('ready', encoding='utf-8')
    time.sleep(1.2)
"""
        process = subprocess.Popen(
            [sys.executable, "-B", "-c", child, str(lock_path), str(ready_path)],
            cwd=Path.cwd(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        deadline = time.monotonic() + 5
        while not ready_path.exists() and process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.02)
        try:
            self.assertTrue(ready_path.exists(), "child process did not acquire its lock")
            started = time.monotonic()
            with self.assertRaises(FileLockTimeout):
                with _job_file_lock(lock_path, timeout_seconds=0.15):
                    self.fail("contending process unexpectedly acquired the lock")
            self.assertLess(time.monotonic() - started, 1.0)
            process.wait(timeout=5)
            self.assertEqual(process.returncode, 0, process.stderr.read())
            with _job_file_lock(lock_path, timeout_seconds=0.3):
                self.assertTrue(lock_path.exists())
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)

    @unittest.skipUnless(sys.platform == "win32", "Windows msvcrt lock behavior only")
    def test_windows_duplicate_worker_dispatch_cannot_take_over_live_process(self):
        self._create_job()
        lock_path = (
            Path(self.worker_lock_root.name)
            / ".video-worker-locks"
            / "JOB_000801.lock"
        )
        ready_path = Path(self.worker_lock_root.name) / "worker-lock-ready"
        child = """
import sys, time
from pathlib import Path
from backend.video.scene_preview import _job_file_lock
with _job_file_lock(Path(sys.argv[1])):
    Path(sys.argv[2]).write_text('ready', encoding='utf-8')
    time.sleep(1.0)
"""
        process = subprocess.Popen(
            [sys.executable, "-B", "-c", child, str(lock_path), str(ready_path)],
            cwd=Path.cwd(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        deadline = time.monotonic() + 5
        while not ready_path.exists() and process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.02)
        try:
            self.assertTrue(ready_path.exists(), "child worker did not acquire the job lock")
            started = time.monotonic()
            with patch("backend.jobs.generation_job.WORKER_LOCK_WAIT_SECONDS", 0.15):
                run_video_generation_job("JOB_000801")
            self.assertLess(time.monotonic() - started, 1.0)
            self.assertEqual(self._job().status, "QUEUED")
            process.wait(timeout=5)
            self.assertEqual(process.returncode, 0, process.stderr.read())
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
