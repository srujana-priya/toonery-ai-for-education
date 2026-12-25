"""Database-backed mocked tests for final-video ownership and persistence."""
from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from sqlalchemy import create_engine, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.database.models import Base, GeneratedAsset, GenerationJob, Lesson, Student, VideoPlan, VideoScene
from backend.utils.files import get_final_video_path, get_scene_file_path, project_relative_path
from backend.video.assembly_stage import AssemblyStageError, assemble_or_verify_video_job
from backend.video.ffmpeg_assembler import VideoAssemblyError
from backend.video.final_validation_stage import (
    FinalVideoValidationError,
    validate_and_complete_video_job,
)


class VideoAssemblyStageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix=".wh-assembly-stage-", dir=Path.cwd())
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.project_root = self.root / "project"
        self.generated_root = self.project_root / "generated"
        self.generated_root.mkdir(parents=True)
        self.settings = SimpleNamespace(
            project_root=self.project_root, generated_root=self.generated_root,
            ffmpeg_path="unused", ffprobe_path="unused",
        )
        for target in (
            "backend.video.assembly_stage.get_settings",
            "backend.video.ffmpeg_assembler.get_settings",
            "backend.video.synchronizer.get_settings",
            "backend.video.synchronization_stage.get_settings",
            "backend.video.scene_render_stage.get_settings",
            "backend.utils.files.get_settings",
        ):
            item = patch(target, return_value=self.settings)
            item.start()
            self.addCleanup(item.stop)
        self.engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.addCleanup(self.engine.dispose)
        self.SessionLocal = sessionmaker(bind=self.engine, class_=Session, expire_on_commit=False)
        self.student_id = "STU_000821"
        self.lesson_id = "LES_000821"
        self.plan_id = "VPL_000821"
        self.job_id = "JOB_000821"
        self.scene = {
            "scene_id": "SCN_000821", "sequence_number": 1,
            "purpose": "Explain the queue.", "narration": "Items leave in order.",
            "visuals": [], "target_duration": 2.0,
            "transitions": [{"action": "RESET", "primitive_ids": []}], "emphasis": [],
        }
        self.now = datetime.now(timezone.utc)
        with self.SessionLocal() as db:
            db.add_all([
                Student(student_id=self.student_id, name="Assembly", email="assembly@test.invalid",
                        password_hash="unused", created_at=self.now, updated_at=self.now,
                        is_active=True),
                Lesson(lesson_id=self.lesson_id, student_id=self.student_id,
                       learning_path_id=None, topic="Queues", title="Queues", level=1,
                       objective="Explain queues", original_input="", notes=None,
                       lesson_json="{}", status="GENERATED", created_at=self.now,
                       updated_at=self.now),
                VideoPlan(video_plan_id=self.plan_id, lesson_id=self.lesson_id,
                          student_id=self.student_id, plan_json=json.dumps({
                              "video_plan_id": self.plan_id, "lesson_id": self.lesson_id,
                              "student_id": self.student_id, "title": "Queues",
                              "scenes": [self.scene], "status": "VALIDATED",
                              "input_snapshot": {"source_lesson_id": self.lesson_id, "level": 1},
                          }), status="VALIDATED", created_at=self.now, updated_at=self.now),
                GenerationJob(generation_job_id=self.job_id, student_id=self.student_id,
                              lesson_id=self.lesson_id, video_plan_id=self.plan_id,
                              requested_level=1, job_type="VIDEO", status="ASSEMBLING",
                              progress_percent=95.0, error_message=None, started_at=self.now,
                              completed_at=None, created_at=self.now, updated_at=self.now),
                VideoScene(scene_id=self.scene["scene_id"], video_plan_id=self.plan_id,
                           lesson_id=self.lesson_id, sequence_number=1,
                           purpose=self.scene["purpose"], narration=self.scene["narration"],
                           visual_json="[]", target_duration=2.0,
                           transitions_json=json.dumps(self.scene["transitions"]),
                           emphasis_json="[]", actual_duration=1.0, status="SYNCHRONIZED",
                           created_at=self.now, updated_at=self.now),
            ])
            for kind, path, asset_id in (
                ("AUDIO", self._audio_path(), "AST_008211"),
                ("VIDEO", self._video_path(), "AST_008212"),
                ("SUBTITLE", self._subtitle_path(), "AST_008213"),
            ):
                path.parent.mkdir(parents=True, exist_ok=True)
                if kind == "SUBTITLE":
                    path.write_text("1\n00:00:00,000 --> 00:00:00,900\nCue\n", encoding="utf-8")
                else:
                    path.write_bytes((kind + " fixture").encode())
                db.add(GeneratedAsset(
                    asset_id=asset_id, student_id=self.student_id, lesson_id=self.lesson_id,
                    video_plan_id=self.plan_id, scene_id=self.scene["scene_id"],
                    asset_type=kind, file_path=project_relative_path(path),
                    file_size=path.stat().st_size, created_at=self.now,
                ))
            db.commit()
        self.asset_id_patch = patch(
            "backend.video.assembly_stage.generate_asset_id", return_value="AST_008214",
        )
        self.asset_id_patch.start()
        self.addCleanup(self.asset_id_patch.stop)

    def _audio_path(self):
        return (self.generated_root / "students" / self.student_id / "lessons" / self.lesson_id
                / "audio" / self.plan_id / "scenes" / "scene_000001" / "scene_000001.wav")

    def _video_path(self):
        return get_scene_file_path(self.student_id, self.lesson_id, 1, "mp4")

    def _subtitle_path(self):
        return get_scene_file_path(self.student_id, self.lesson_id, 1, "srt")

    def _final_path(self):
        return get_final_video_path(self.student_id, self.lesson_id)

    def _mock_assemble(self, scene_inputs, output_path):
        self.assertEqual([item["scene_id"] for item in scene_inputs], [self.scene["scene_id"]])
        target = Path(output_path)
        target.write_bytes(b"mock verified h264/aac mp4")
        return str(target)

    def _assets(self, kind="FINAL_VIDEO"):
        with self.SessionLocal() as db:
            return list(db.scalars(select(GeneratedAsset).where(
                GeneratedAsset.asset_type == kind,
            )).all())

    def _job_status(self):
        with self.SessionLocal() as db:
            return db.get(GenerationJob, self.job_id).status

    def test_assembles_ordered_inputs_persists_plan_owned_asset_and_leaves_job_assembling(self):
        with patch("backend.video.assembly_stage.assemble_video", side_effect=self._mock_assemble):
            with self.SessionLocal() as db:
                assemble_or_verify_video_job(db, self.job_id)
        assets = self._assets()
        self.assertEqual(len(assets), 1)
        asset = assets[0]
        self.assertEqual(asset.asset_type, "FINAL_VIDEO")
        self.assertIsNone(asset.scene_id)
        self.assertEqual(asset.video_plan_id, self.plan_id)
        self.assertEqual(asset.file_path, project_relative_path(self._final_path()))
        self.assertEqual(asset.file_size, self._final_path().stat().st_size)
        with self.SessionLocal() as db:
            self.assertEqual(db.get(GenerationJob, self.job_id).status, "ASSEMBLING")
            self.assertEqual(db.get(VideoScene, self.scene["scene_id"]).status, "SYNCHRONIZED")

    def test_unrecorded_existing_output_is_preserved_and_blocks_assembly(self):
        self._final_path().write_bytes(b"unrecorded")
        with patch("backend.video.assembly_stage.assemble_video") as assembler:
            with self.SessionLocal() as db:
                with self.assertRaisesRegex(AssemblyStageError, "unrecorded"):
                    assemble_or_verify_video_job(db, self.job_id)
        assembler.assert_not_called()
        self.assertEqual(self._final_path().read_bytes(), b"unrecorded")
        self.assertEqual(self._assets(), [])

    def test_matching_recorded_output_is_reverified_and_reused(self):
        target = self._final_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"recorded output")
        with self.SessionLocal() as db:
            db.add(GeneratedAsset(
                asset_id="AST_008215", student_id=self.student_id, lesson_id=self.lesson_id,
                video_plan_id=self.plan_id, scene_id=None, asset_type="FINAL_VIDEO",
                file_path=project_relative_path(target), file_size=target.stat().st_size,
                created_at=self.now,
            ))
            db.commit()
        with patch("backend.video.assembly_stage.assemble_video") as assembler, \
             patch("backend.video.assembly_stage.verify_assembled_video", return_value=str(target.resolve())) as verify:
            with self.SessionLocal() as db:
                assemble_or_verify_video_job(db, self.job_id)
        assembler.assert_not_called()
        verify.assert_called_once()
        self.assertEqual(len(self._assets()), 1)

    def test_wrong_scene_status_or_asset_owner_blocks_before_assembly(self):
        with self.SessionLocal() as db:
            row = db.get(VideoScene, self.scene["scene_id"])
            row.status = "RENDERED"
            db.commit()
        with patch("backend.video.assembly_stage.assemble_video") as assembler:
            with self.SessionLocal() as db:
                with self.assertRaises(AssemblyStageError):
                    assemble_or_verify_video_job(db, self.job_id)
        assembler.assert_not_called()
        with self.SessionLocal() as db:
            row = db.get(VideoScene, self.scene["scene_id"])
            row.status = "SYNCHRONIZED"
            audio = db.scalar(select(GeneratedAsset).where(GeneratedAsset.asset_type == "AUDIO"))
            audio.student_id = "STU_000999"
            db.commit()
        with self.SessionLocal() as db:
            with self.assertRaises(AssemblyStageError):
                assemble_or_verify_video_job(db, self.job_id)
        self.assertFalse(self._final_path().exists())

    def test_persistence_failure_keeps_published_file_without_final_asset(self):
        with patch("backend.video.assembly_stage.assemble_video", side_effect=self._mock_assemble), \
             patch.object(Session, "commit", side_effect=SQLAlchemyError("simulated commit failure")):
            with self.SessionLocal() as db:
                with self.assertRaisesRegex(AssemblyStageError, "metadata"):
                    assemble_or_verify_video_job(db, self.job_id)
        self.assertTrue(self._final_path().is_file())
        self.assertEqual(self._assets(), [])
        with self.SessionLocal() as db:
            self.assertEqual(db.get(GenerationJob, self.job_id).status, "ASSEMBLING")

    def test_worker_reentry_reuses_assembly_asset_without_overwriting(self):
        with patch("backend.video.assembly_stage.assemble_video", side_effect=self._mock_assemble):
            with self.SessionLocal() as db:
                assemble_or_verify_video_job(db, self.job_id)
        first = self._final_path().read_bytes()
        with patch("backend.video.assembly_stage.assemble_video") as assembler, \
             patch("backend.video.assembly_stage.verify_assembled_video", return_value=str(self._final_path().resolve())):
            with self.SessionLocal() as db:
                assemble_or_verify_video_job(db, self.job_id)
        assembler.assert_not_called()
        self.assertEqual(self._final_path().read_bytes(), first)
        self.assertEqual(len(self._assets()), 1)

    def _persist_assembled_output(self):
        with patch("backend.video.assembly_stage.assemble_video", side_effect=self._mock_assemble):
            with self.SessionLocal() as db:
                assemble_or_verify_video_job(db, self.job_id)

    def test_final_validation_completes_only_after_fresh_probe_succeeds(self):
        self._persist_assembled_output()
        with patch("backend.video.final_validation_stage.verify_assembled_video",
                   return_value=str(self._final_path().resolve())) as verify:
            with self.SessionLocal() as db:
                validate_and_complete_video_job(db, self.job_id)
        verify.assert_called_once()
        self.assertEqual(verify.call_args.args[0], str(self._final_path().resolve()))
        with self.SessionLocal() as db:
            job = db.get(GenerationJob, self.job_id)
            self.assertEqual(job.status, "COMPLETED")
            self.assertEqual(job.progress_percent, 100.0)

    def test_validation_failure_never_completes_job(self):
        self._persist_assembled_output()
        with patch("backend.video.final_validation_stage.verify_assembled_video",
                   side_effect=VideoAssemblyError("probe detail")):
            with self.SessionLocal() as db:
                with self.assertRaises(FinalVideoValidationError):
                    validate_and_complete_video_job(db, self.job_id)
        self.assertEqual(self._job_status(), "ASSEMBLING")

    def test_wrong_plan_or_missing_final_asset_blocks_completion(self):
        self._persist_assembled_output()
        with self.SessionLocal() as db:
            asset = db.scalar(select(GeneratedAsset).where(
                GeneratedAsset.asset_type == "FINAL_VIDEO",
            ))
            asset.video_plan_id = None
            db.commit()
        with patch("backend.video.final_validation_stage.verify_assembled_video") as verify:
            with self.SessionLocal() as db:
                with self.assertRaises(FinalVideoValidationError):
                    validate_and_complete_video_job(db, self.job_id)
        verify.assert_not_called()
        self.assertEqual(self._job_status(), "ASSEMBLING")
        with self.SessionLocal() as db:
            asset = db.scalar(select(GeneratedAsset).where(
                GeneratedAsset.asset_type == "FINAL_VIDEO",
            ))
            db.delete(asset)
            db.commit()
        with patch("backend.video.final_validation_stage.verify_assembled_video") as verify:
            with self.SessionLocal() as db:
                with self.assertRaises(FinalVideoValidationError):
                    validate_and_complete_video_job(db, self.job_id)
        verify.assert_not_called()
        self.assertEqual(self._job_status(), "ASSEMBLING")

    def test_duplicate_final_asset_rows_block_completion(self):
        self._persist_assembled_output()
        asset = self._assets()[0]
        with self.SessionLocal() as db:
            db.add(GeneratedAsset(
                asset_id="AST_008215", student_id=asset.student_id,
                lesson_id=asset.lesson_id, video_plan_id=asset.video_plan_id,
                scene_id=None, asset_type="FINAL_VIDEO", file_path=asset.file_path,
                file_size=asset.file_size, created_at=self.now,
            ))
            db.commit()
        with patch("backend.video.final_validation_stage.verify_assembled_video") as verify:
            with self.SessionLocal() as db:
                with self.assertRaises(FinalVideoValidationError):
                    validate_and_complete_video_job(db, self.job_id)
        verify.assert_not_called()
        self.assertEqual(self._job_status(), "ASSEMBLING")

    def test_missing_or_empty_recorded_final_file_blocks_completion(self):
        self._persist_assembled_output()
        output = self._final_path()
        output.unlink()
        with patch("backend.video.final_validation_stage.verify_assembled_video") as verify:
            with self.SessionLocal() as db:
                with self.assertRaises(FinalVideoValidationError):
                    validate_and_complete_video_job(db, self.job_id)
        verify.assert_not_called()
        output.write_bytes(b"")
        with patch("backend.video.final_validation_stage.verify_assembled_video") as verify:
            with self.SessionLocal() as db:
                with self.assertRaises(FinalVideoValidationError):
                    validate_and_complete_video_job(db, self.job_id)
        verify.assert_not_called()
        self.assertEqual(self._job_status(), "ASSEMBLING")

    def test_validation_commit_failure_does_not_report_completion(self):
        self._persist_assembled_output()
        with patch("backend.video.final_validation_stage.verify_assembled_video",
                   return_value=str(self._final_path().resolve())), \
             patch.object(Session, "commit", side_effect=SQLAlchemyError("commit failed")):
            with self.SessionLocal() as db:
                with self.assertRaises(FinalVideoValidationError):
                    validate_and_complete_video_job(db, self.job_id)
        self.assertEqual(self._job_status(), "ASSEMBLING")

    def test_completed_job_is_idempotent_and_not_revalidated(self):
        self._persist_assembled_output()
        with self.SessionLocal() as db:
            job = db.get(GenerationJob, self.job_id)
            job.status = "COMPLETED"
            db.commit()
        with patch("backend.video.final_validation_stage.verify_assembled_video") as verify:
            with self.SessionLocal() as db:
                validate_and_complete_video_job(db, self.job_id)
        verify.assert_not_called()


if __name__ == "__main__":
    unittest.main()
