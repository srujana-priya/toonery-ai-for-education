"""Database-backed tests for the ASSEMBLING synchronization checkpoint."""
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

from backend.database.models import (
    Base, GeneratedAsset, GenerationJob, Lesson, Student, VideoPlan, VideoScene,
)
from backend.utils.files import get_scene_file_path, project_relative_path, resolve_project_path
from backend.video.synchronization_stage import (
    SynchronizationStageError,
    synchronize_or_verify_video_job,
)


def _scene(sequence: int) -> dict:
    return {
        "scene_id": f"SCN_00081{sequence}",
        "sequence_number": sequence,
        "purpose": f"Scene {sequence}",
        "narration": f"Narration for scene {sequence}.",
        "visuals": [],
        "target_duration": 2.0,
        "transitions": [{"action": "RESET", "primitive_ids": []}],
        "emphasis": [],
    }


class VideoSynchronizationStageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix=".wh-sync-stage-", dir=Path.cwd())
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.project_root = self.root / "project"
        self.generated_root = self.project_root / "generated"
        self.generated_root.mkdir(parents=True)
        self.settings = SimpleNamespace(
            project_root=self.project_root,
            generated_root=self.generated_root,
            ffmpeg_path="unused",
            ffprobe_path="unused",
        )
        for target in (
            "backend.video.synchronization_stage.get_settings",
            "backend.utils.files.get_settings",
        ):
            p = patch(target, return_value=self.settings)
            p.start()
            self.addCleanup(p.stop)

        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                                    poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.addCleanup(self.engine.dispose)
        self.SessionLocal = sessionmaker(bind=self.engine, class_=Session, expire_on_commit=False)
        self.student_id = "STU_000811"
        self.lesson_id = "LES_000811"
        self.plan_id = "VPL_000811"
        self.job_id = "JOB_000811"
        self.scenes = [_scene(1), _scene(2)]
        self.now = datetime.now(timezone.utc)
        with self.SessionLocal() as db:
            db.add_all([
                Student(student_id=self.student_id, name="Sync", email="sync@test.invalid",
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
                              "scenes": self.scenes, "status": "VALIDATED",
                              "input_snapshot": {"source_lesson_id": self.lesson_id, "level": 1},
                          }), status="VALIDATED", created_at=self.now, updated_at=self.now),
                GenerationJob(generation_job_id=self.job_id, student_id=self.student_id,
                              lesson_id=self.lesson_id, video_plan_id=self.plan_id,
                              requested_level=1, job_type="VIDEO", status="ASSEMBLING",
                              progress_percent=90.0, error_message=None, started_at=self.now,
                              completed_at=None, created_at=self.now, updated_at=self.now),
            ])
            for index, scene in enumerate(self.scenes, start=1):
                row = VideoScene(
                    scene_id=scene["scene_id"], video_plan_id=self.plan_id,
                    lesson_id=self.lesson_id, sequence_number=index,
                    purpose=scene["purpose"], narration=scene["narration"],
                    visual_json=json.dumps(scene["visuals"]), target_duration=2.0,
                    transitions_json=json.dumps(scene["transitions"]),
                    emphasis_json=json.dumps(scene["emphasis"]),
                    actual_duration=float(index), status="RENDERED",
                    created_at=self.now, updated_at=self.now,
                )
                db.add(row)
                for kind, path, asset_id in (
                    ("AUDIO", self._audio_path(index), f"AST_0081{index}1"),
                    ("VIDEO", self._video_path(index), f"AST_0081{index}2"),
                    ("SUBTITLE", self._subtitle_path(index), f"AST_0081{index}3"),
                ):
                    path.parent.mkdir(parents=True, exist_ok=True)
                    if kind == "SUBTITLE":
                        path.write_text(f"subtitle scene {index}", encoding="utf-8")
                    else:
                        path.write_bytes(f"{kind}-{index}".encode())
                    db.add(GeneratedAsset(
                        asset_id=asset_id, student_id=self.student_id,
                        lesson_id=self.lesson_id, video_plan_id=self.plan_id,
                        scene_id=scene["scene_id"], asset_type=kind,
                        file_path=project_relative_path(path), file_size=path.stat().st_size,
                        created_at=self.now,
                    ))
            db.commit()
        self.sync_calls = []
        self.sync_patch = patch(
            "backend.video.synchronization_stage.synchronize_scene",
            side_effect=self._synchronize,
        )
        self.sync_patch.start()
        self.addCleanup(self.sync_patch.stop)
        self.audio_probe = patch(
            "backend.video.synchronization_stage.probe_audio_duration",
            side_effect=lambda path, _probe: 1.0 if "scene_000001" in str(path) else 2.0,
        )
        self.audio_probe.start()
        self.addCleanup(self.audio_probe.stop)

    def _audio_path(self, sequence):
        return (self.generated_root / "students" / self.student_id / "lessons" / self.lesson_id
                / "audio" / self.plan_id / "scenes" / f"scene_{sequence:06d}"
                / f"scene_{sequence:06d}.wav")

    def _video_path(self, sequence):
        return get_scene_file_path(self.student_id, self.lesson_id, sequence, "mp4")

    def _subtitle_path(self, sequence):
        return get_scene_file_path(self.student_id, self.lesson_id, sequence, "srt")

    def _synchronize(self, scene, audio_info, video_path, subtitle_path):
        self.sync_calls.append((scene["sequence_number"], audio_info, video_path, subtitle_path))
        return {
            "scene_id": scene["scene_id"],
            "video_path": video_path,
            "audio_path": audio_info["audio_path"],
            "subtitle_path": subtitle_path,
            "actual_duration": audio_info["measured_duration"],
            "synchronized": True,
        }

    def _statuses(self):
        with self.SessionLocal() as db:
            return [row.status for row in db.scalars(
                select(VideoScene).order_by(VideoScene.sequence_number)
            ).all()]

    def _job_status(self):
        with self.SessionLocal() as db:
            return db.get(GenerationJob, self.job_id).status

    def test_verifies_in_scene_order_and_commits_synchronized_statuses_only(self):
        original_files = [self._video_path(i).read_bytes() for i in (1, 2)]
        with self.SessionLocal() as db:
            synchronize_or_verify_video_job(db, self.job_id)
        self.assertEqual([call[0] for call in self.sync_calls], [1, 2])
        self.assertEqual(self._statuses(), ["SYNCHRONIZED", "SYNCHRONIZED"])
        self.assertEqual(self._job_status(), "ASSEMBLING")
        self.assertEqual([self._video_path(i).read_bytes() for i in (1, 2)], original_files)

    def test_missing_or_duplicate_required_asset_blocks_all_scene_updates(self):
        with self.SessionLocal() as db:
            db.query(GeneratedAsset).filter(
                GeneratedAsset.scene_id == self.scenes[1]["scene_id"],
                GeneratedAsset.asset_type == "SUBTITLE",
            ).delete()
            db.commit()
        with self.SessionLocal() as db:
            with self.assertRaises(SynchronizationStageError):
                synchronize_or_verify_video_job(db, self.job_id)
        self.assertEqual(self._statuses(), ["RENDERED", "RENDERED"])

        with self.SessionLocal() as db:
            asset = db.scalar(select(GeneratedAsset).where(
                GeneratedAsset.scene_id == self.scenes[0]["scene_id"],
                GeneratedAsset.asset_type == "AUDIO",
            ))
            db.add(GeneratedAsset(
                asset_id="AST_009999", student_id=self.student_id, lesson_id=self.lesson_id,
                video_plan_id=self.plan_id, scene_id=self.scenes[0]["scene_id"],
                asset_type="AUDIO", file_path=asset.file_path, file_size=asset.file_size,
                created_at=self.now,
            ))
            db.commit()
        with self.SessionLocal() as db:
            with self.assertRaises(SynchronizationStageError):
                synchronize_or_verify_video_job(db, self.job_id)
        self.assertEqual(self._statuses(), ["RENDERED", "RENDERED"])

    def test_wrong_owner_and_file_size_mismatch_are_rejected(self):
        with self.SessionLocal() as db:
            audio = db.scalar(select(GeneratedAsset).where(
                GeneratedAsset.scene_id == self.scenes[0]["scene_id"],
                GeneratedAsset.asset_type == "AUDIO",
            ))
            audio.student_id = "STU_009999"
            db.commit()
        with self.SessionLocal() as db:
            with self.assertRaises(SynchronizationStageError):
                synchronize_or_verify_video_job(db, self.job_id)
        self.assertEqual(self._statuses(), ["RENDERED", "RENDERED"])

        with self.SessionLocal() as db:
            audio = db.scalar(select(GeneratedAsset).where(
                GeneratedAsset.scene_id == self.scenes[0]["scene_id"],
                GeneratedAsset.asset_type == "AUDIO",
            ))
            audio.student_id = self.student_id
            audio.file_size += 2
            db.commit()
        with self.SessionLocal() as db:
            with self.assertRaises(SynchronizationStageError):
                synchronize_or_verify_video_job(db, self.job_id)
        self.assertEqual(self._statuses(), ["RENDERED", "RENDERED"])

    def test_commit_failure_rolls_back_every_scene_status(self):
        with patch.object(Session, "commit", side_effect=SQLAlchemyError("test failure")):
            with self.SessionLocal() as db:
                with self.assertRaises(SynchronizationStageError):
                    synchronize_or_verify_video_job(db, self.job_id)
        self.assertEqual(self._statuses(), ["RENDERED", "RENDERED"])

    def test_resume_reverifies_synchronized_rows_without_mutating_assets(self):
        with self.SessionLocal() as db:
            rows = db.scalars(select(VideoScene)).all()
            for row in rows:
                row.status = "SYNCHRONIZED"
            db.commit()
        self.sync_calls.clear()
        with self.SessionLocal() as db:
            synchronize_or_verify_video_job(db, self.job_id)
        self.assertEqual([call[0] for call in self.sync_calls], [1, 2])
        self.assertEqual(self._statuses(), ["SYNCHRONIZED", "SYNCHRONIZED"])


if __name__ == "__main__":
    unittest.main()
