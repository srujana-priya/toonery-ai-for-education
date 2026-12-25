"""Database-backed, provider-free tests for subtitle checkpoint persistence."""
from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from sqlalchemy import create_engine, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.database.models import (
    Base, GeneratedAsset, GenerationJob, Lesson, Student, VideoPlan, VideoScene,
)
from backend.utils.files import get_scene_file_path, project_relative_path, resolve_project_path
from backend.video.subtitle_generator import build_srt, parse_srt
from backend.video.subtitle_stage import (
    SubtitleStageError,
    generate_or_verify_scene_subtitles,
)


def _scene(sequence: int) -> dict:
    return {
        "scene_id": f"SCN_00092{sequence}",
        "sequence_number": sequence,
        "purpose": f"Explain subtitle scene {sequence}.",
        "narration": f"Narration for scene {sequence}.",
        "visuals": [],
        "target_duration": 3.0,
        "transitions": [{"action": "RESET", "primitive_ids": []}],
        "emphasis": [],
    }


def _duration_for(path: str | Path) -> float:
    return 1.25 if "scene_000001" in str(path) else 2.5


class VideoSubtitleStageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix=".wh-subtitle-stage-", dir=Path.cwd())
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
            "backend.video.subtitle_stage.get_settings",
            "backend.video.scene_render_stage.get_settings",
            "backend.video.subtitle_generator.get_settings",
            "backend.utils.files.get_settings",
        ):
            p = patch(target, return_value=self.settings)
            p.start()
            self.addCleanup(p.stop)

        self.engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.addCleanup(self.engine.dispose)
        self.SessionLocal = sessionmaker(bind=self.engine, class_=Session, expire_on_commit=False)
        self.plan_id = "VPL_000921"
        self.job_id = "JOB_000921"
        self.scenes = [_scene(1), _scene(2)]
        now = datetime.now(timezone.utc)
        with self.SessionLocal() as db:
            db.add_all([
                Student(student_id="STU_000921", name="Subtitle", email="subtitle@test.invalid",
                        password_hash="unused", created_at=now, updated_at=now, is_active=True),
                Lesson(lesson_id="LES_000921", student_id="STU_000921", learning_path_id=None,
                       topic="Stacks", title="Stacks", level=1, objective="Explain.",
                       original_input="", notes=None, lesson_json="{}", status="GENERATED",
                       created_at=now, updated_at=now),
                VideoPlan(video_plan_id=self.plan_id, lesson_id="LES_000921",
                          student_id="STU_000921", plan_json=json.dumps({
                              "video_plan_id": self.plan_id, "lesson_id": "LES_000921",
                              "student_id": "STU_000921", "title": "Stacks",
                              "scenes": self.scenes, "status": "VALIDATED",
                              "input_snapshot": {"source_lesson_id": "LES_000921", "level": 1},
                          }), status="VALIDATED", created_at=now, updated_at=now),
                GenerationJob(generation_job_id=self.job_id, student_id="STU_000921",
                              lesson_id="LES_000921", video_plan_id=self.plan_id,
                              requested_level=1, job_type="VIDEO", status="GENERATING_SUBTITLES",
                              progress_percent=85.0, error_message=None, started_at=now,
                              completed_at=None, created_at=now, updated_at=now),
            ])
            for index, scene in enumerate(self.scenes, start=1):
                duration = (1.25, 2.5)[index - 1]
                row = VideoScene(
                    scene_id=scene["scene_id"], video_plan_id=self.plan_id,
                    lesson_id="LES_000921", sequence_number=index,
                    purpose=scene["purpose"], narration=scene["narration"],
                    visual_json=json.dumps(scene["visuals"]), target_duration=3.0,
                    transitions_json=json.dumps(scene["transitions"]),
                    emphasis_json=json.dumps(scene["emphasis"]), actual_duration=duration,
                    status="RENDERED", created_at=now, updated_at=now,
                )
                db.add(row)
                audio_path = self._audio_path(index)
                audio_path.parent.mkdir(parents=True, exist_ok=True)
                audio_path.write_bytes(b"wav fixture")
                db.add(GeneratedAsset(
                    asset_id=f"AST_0092{index}1", student_id="STU_000921",
                    lesson_id="LES_000921", video_plan_id=self.plan_id,
                    scene_id=scene["scene_id"], asset_type="AUDIO",
                    file_path=self._audio_relative(index), file_size=audio_path.stat().st_size,
                    created_at=now,
                ))
                video_path, video_relative = self._video_location(row)
                video_path.parent.mkdir(parents=True, exist_ok=True)
                video_path.write_bytes(b"video fixture")
                db.add(GeneratedAsset(
                    asset_id=f"AST_0092{index}2", student_id="STU_000921",
                    lesson_id="LES_000921", video_plan_id=self.plan_id,
                    scene_id=scene["scene_id"], asset_type="VIDEO",
                    file_path=video_relative, file_size=video_path.stat().st_size,
                    created_at=now,
                ))
            db.commit()

    def _audio_relative(self, sequence: int) -> str:
        return (
            f"generated/students/STU_000921/lessons/LES_000921/audio/{self.plan_id}/scenes/"
            f"scene_{sequence:06d}/scene_{sequence:06d}.wav"
        )

    def _audio_path(self, sequence: int) -> Path:
        return resolve_project_path(self._audio_relative(sequence))

    def _video_location(self, row: VideoScene) -> tuple[Path, str]:
        return (
            get_scene_file_path("STU_000921", "LES_000921", row.sequence_number, "mp4"),
            project_relative_path(get_scene_file_path(
                "STU_000921", "LES_000921", row.sequence_number, "mp4"
            )),
        )

    def _subtitle_path(self, sequence: int) -> Path:
        return get_scene_file_path("STU_000921", "LES_000921", sequence, "srt")

    def _generator(self, calls: list):
        from backend.video.subtitle_generator import generate_subtitles as real_generate

        def generate(scene_id, narration, duration, output_path):
            calls.append((scene_id, narration, duration))
            return real_generate(scene_id, narration, duration, output_path)
        return generate

    def _run(self, *, generator=None, ids=None):
        with patch("backend.video.scene_render_stage.probe_audio_duration", side_effect=_duration_for), \
             patch("backend.video.subtitle_stage._verify_video_asset", return_value=None), \
             patch("backend.video.subtitle_stage.generate_subtitles", side_effect=generator), \
             patch("backend.video.subtitle_stage.generate_asset_id",
                   side_effect=ids or ["AST_009213", "AST_009214"]):
            with self.SessionLocal() as db:
                generate_or_verify_scene_subtitles(db, self.job_id)

    def test_generates_ordered_srt_assets_from_persisted_narration_and_duration(self):
        calls = []
        self._run(generator=self._generator(calls))
        self.assertEqual(calls, [
            (self.scenes[0]["scene_id"], self.scenes[0]["narration"], 1.25),
            (self.scenes[1]["scene_id"], self.scenes[1]["narration"], 2.5),
        ])
        with self.SessionLocal() as db:
            self.assertEqual(db.get(GenerationJob, self.job_id).status, "ASSEMBLING")
            assets = list(db.scalars(select(GeneratedAsset).where(
                GeneratedAsset.asset_type == "SUBTITLE"
            ).order_by(GeneratedAsset.scene_id)))
            self.assertEqual(len(assets), 2)
            self.assertEqual([db.get(VideoScene, row["scene_id"]).status for row in self.scenes],
                             ["RENDERED", "RENDERED"])
        self.assertEqual(len(parse_srt(self._subtitle_path(1).read_text(encoding="utf-8"), 1.25)), 1)
        self.assertEqual(len(parse_srt(self._subtitle_path(2).read_text(encoding="utf-8"), 2.5)), 1)

    def test_resume_reuses_verified_recorded_subtitle_and_generates_only_missing_scene(self):
        with self.SessionLocal() as db:
            row = db.get(VideoScene, self.scenes[0]["scene_id"])
            path = self._subtitle_path(1)
            path.parent.mkdir(parents=True, exist_ok=True)
            content = build_srt(row.narration, float(row.actual_duration))
            path.write_text(content, encoding="utf-8")
            db.add(GeneratedAsset(
                asset_id="AST_009215", student_id="STU_000921", lesson_id="LES_000921",
                video_plan_id=self.plan_id, scene_id=row.scene_id, asset_type="SUBTITLE",
                file_path=project_relative_path(path), file_size=path.stat().st_size,
                created_at=datetime.now(timezone.utc),
            ))
            db.commit()
        before = self._subtitle_path(1).read_bytes()
        calls = []
        self._run(generator=self._generator(calls), ids=["AST_009216"])
        self.assertEqual([item[0] for item in calls], [self.scenes[1]["scene_id"]])
        self.assertEqual(self._subtitle_path(1).read_bytes(), before)
        self.assertEqual(self._job_status(), "ASSEMBLING")

    def test_orphan_srt_is_preserved_and_not_adopted(self):
        path = self._subtitle_path(1)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("unrecorded", encoding="utf-8")
        before = path.read_bytes()
        with patch("backend.video.scene_render_stage.probe_audio_duration", side_effect=_duration_for), \
             patch("backend.video.subtitle_stage._verify_video_asset", return_value=None), \
             patch("backend.video.subtitle_stage.generate_subtitles") as generator:
            with self.SessionLocal() as db, self.assertRaises(SubtitleStageError):
                generate_or_verify_scene_subtitles(db, self.job_id)
        generator.assert_not_called()
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(self._job_status(), "GENERATING_SUBTITLES")

    def test_invalid_generated_srt_is_rejected_and_not_persisted(self):
        def invalid(scene_id, narration, duration, output_path):
            target = resolve_project_path(output_path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("not an SRT", encoding="utf-8")
            return output_path

        with patch("backend.video.scene_render_stage.probe_audio_duration", side_effect=_duration_for), \
             patch("backend.video.subtitle_stage._verify_video_asset", return_value=None), \
             patch("backend.video.subtitle_stage.generate_subtitles", side_effect=invalid):
            with self.SessionLocal() as db, self.assertRaises(SubtitleStageError):
                generate_or_verify_scene_subtitles(db, self.job_id)
        self.assertTrue(self._subtitle_path(1).is_file())
        self.assertEqual(self._job_status(), "GENERATING_SUBTITLES")
        with self.SessionLocal() as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(GeneratedAsset).where(
                GeneratedAsset.asset_type == "SUBTITLE")), 0)

    def test_missing_audio_file_fails_without_generating_subtitles(self):
        self._audio_path(1).unlink()
        with patch("backend.video.scene_render_stage.probe_audio_duration", side_effect=_duration_for), \
             patch("backend.video.subtitle_stage._verify_video_asset", return_value=None), \
             patch("backend.video.subtitle_stage.generate_subtitles") as generator:
            with self.SessionLocal() as db, self.assertRaises(SubtitleStageError):
                generate_or_verify_scene_subtitles(db, self.job_id)
        generator.assert_not_called()
        self.assertEqual(self._job_status(), "GENERATING_SUBTITLES")

    def test_audio_duration_mismatch_and_corrupt_audio_block_subtitles(self):
        for error in (ValueError("bad media"), None):
            with self.subTest(error=error):
                side_effect = error if isinstance(error, Exception) else (1.8 if error is None else None)
                with patch("backend.video.scene_render_stage.probe_audio_duration",
                           side_effect=side_effect), \
                     patch("backend.video.subtitle_stage._verify_video_asset", return_value=None), \
                     patch("backend.video.subtitle_stage.generate_subtitles") as generator:
                    with self.SessionLocal() as db, self.assertRaises(SubtitleStageError):
                        generate_or_verify_scene_subtitles(db, self.job_id)
                generator.assert_not_called()

    def test_wrong_audio_or_scene_ownership_fails_before_generation(self):
        with self.SessionLocal() as db:
            asset = db.scalar(select(GeneratedAsset).where(GeneratedAsset.asset_type == "AUDIO"))
            asset.student_id = "STU_000922"
            db.commit()
        with patch("backend.video.scene_render_stage.probe_audio_duration", side_effect=_duration_for), \
             patch("backend.video.subtitle_stage._verify_video_asset", return_value=None), \
             patch("backend.video.subtitle_stage.generate_subtitles") as generator:
            with self.SessionLocal() as db, self.assertRaises(SubtitleStageError):
                generate_or_verify_scene_subtitles(db, self.job_id)
        generator.assert_not_called()

    def test_wrong_rendered_video_owner_fails_before_subtitle_generation(self):
        with self.SessionLocal() as db:
            asset = db.scalar(select(GeneratedAsset).where(GeneratedAsset.asset_type == "VIDEO"))
            asset.student_id = "STU_000922"
            db.commit()
        with patch("backend.video.scene_render_stage.probe_audio_duration", side_effect=_duration_for), \
             patch("backend.video.subtitle_stage._verify_video_asset", return_value=None), \
             patch("backend.video.subtitle_stage.generate_subtitles") as generator:
            with self.SessionLocal() as db, self.assertRaises(SubtitleStageError):
                generate_or_verify_scene_subtitles(db, self.job_id)
        generator.assert_not_called()

    def test_subtitle_asset_persistence_failure_leaves_orphan_without_checkpoint(self):
        calls = []
        with patch("backend.video.scene_render_stage.probe_audio_duration", side_effect=_duration_for), \
             patch("backend.video.subtitle_stage._verify_video_asset", return_value=None), \
             patch("backend.video.subtitle_stage.generate_subtitles", side_effect=self._generator(calls)), \
             patch("backend.video.subtitle_stage.generate_asset_id", return_value="AST_009217"):
            with self.SessionLocal() as db:
                with patch.object(db, "commit", side_effect=SQLAlchemyError("commit failure")):
                    with self.assertRaises(SubtitleStageError):
                        generate_or_verify_scene_subtitles(db, self.job_id)
        self.assertTrue(self._subtitle_path(1).is_file())
        self.assertEqual(self._job_status(), "GENERATING_SUBTITLES")
        with self.SessionLocal() as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(GeneratedAsset).where(
                GeneratedAsset.asset_type == "SUBTITLE")), 0)

    def test_final_checkpoint_commit_failure_keeps_job_in_subtitle_stage(self):
        calls = []
        with patch("backend.video.scene_render_stage.probe_audio_duration", side_effect=_duration_for), \
             patch("backend.video.subtitle_stage._verify_video_asset", return_value=None), \
             patch("backend.video.subtitle_stage.generate_subtitles",
                   side_effect=self._generator(calls)), \
             patch("backend.video.subtitle_stage.generate_asset_id",
                   side_effect=["AST_009218", "AST_009219"]):
            with self.SessionLocal() as db:
                original_commit = db.commit
                commits = 0

                def fail_checkpoint_commit():
                    nonlocal commits
                    commits += 1
                    if commits == 3:
                        raise SQLAlchemyError("checkpoint commit failure")
                    original_commit()

                with patch.object(db, "commit", side_effect=fail_checkpoint_commit):
                    with self.assertRaises(SQLAlchemyError):
                        generate_or_verify_scene_subtitles(db, self.job_id)
                db.rollback()
        with self.SessionLocal() as db:
            self.assertEqual(db.get(GenerationJob, self.job_id).status, "GENERATING_SUBTITLES")
            self.assertEqual(db.scalar(select(func.count()).select_from(GeneratedAsset).where(
                GeneratedAsset.asset_type == "SUBTITLE")), 2)

    def _job_status(self) -> str:
        with self.SessionLocal() as db:
            return db.get(GenerationJob, self.job_id).status


if __name__ == "__main__":
    unittest.main()
