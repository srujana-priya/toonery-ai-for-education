"""Deterministic tests for audio-duration scene rendering and its checkpoint."""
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
from backend.utils.files import resolve_project_path
from backend.video.scene_render_stage import (
    SceneRenderStageError,
    _find_rendered_asset,
    _scene_video_location,
    render_or_verify_audio_duration_scenes,
)
from backend.video.scene_renderer import _outgoing_state_for_scene
from backend.video.scene_preview import render_or_verify_scene_previews


def _scene(sequence: int) -> dict:
    return {
        "scene_id": f"SCN_00090{sequence}",
        "sequence_number": sequence,
        "purpose": f"Explain step {sequence}.",
        "narration": f"Narration for step {sequence}.",
        "visuals": [],
        "target_duration": 3.0,
        "transitions": [{"action": "RESET", "primitive_ids": []}],
        "emphasis": [],
    }


def _duration_for(path: str | Path) -> float:
    return 1.25 if "scene_000001" in str(path) else 2.5


class VideoSceneRenderStageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix=".wh-scene-render-stage-", dir=Path.cwd())
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.project_root = self.root / "project"
        self.generated_root = self.project_root / "generated"
        self.generated_root.mkdir(parents=True)
        self.settings = SimpleNamespace(
            project_root=self.project_root,
            generated_root=self.generated_root,
            ffmpeg_path="ffmpeg-test-double",
            ffprobe_path="ffprobe-test-double",
        )
        self.settings_patches = [
            patch("backend.video.scene_render_stage.get_settings", return_value=self.settings),
            patch("backend.utils.files.get_settings", return_value=self.settings),
        ]
        for item in self.settings_patches:
            item.start()
            self.addCleanup(item.stop)

        self.engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.addCleanup(self.engine.dispose)
        self.SessionLocal = sessionmaker(bind=self.engine, class_=Session, expire_on_commit=False)
        self.plan_id = "VPL_000901"
        self.job_id = "JOB_000901"
        self.scenes = [_scene(1), _scene(2)]
        self.scenes[0]["visuals"] = [{
            "operation": "CREATE",
            "primitive": {
                "type": "TEXT", "id": "carry_label", "data": {"text": "Stack"},
                "target": None, "position": {}, "style": {},
                "animation": {"kind": "FADE_IN"}, "duration": 0.25,
            },
        }]
        self.scenes[0]["transitions"] = [{"action": "CARRY", "primitive_ids": ["carry_label"]}]
        self.scenes[1]["visuals"] = [{"operation": "REMOVE", "id": "carry_label"}]
        now = datetime.now(timezone.utc)
        with self.SessionLocal() as db:
            db.add_all([
                Student(student_id="STU_000901", name="Render", email="render@test.invalid",
                        password_hash="unused", created_at=now, updated_at=now, is_active=True),
                Lesson(lesson_id="LES_000901", student_id="STU_000901", learning_path_id=None,
                       topic="Stacks", title="Stacks", level=1, objective="Explain.",
                       original_input="", notes=None, lesson_json="{}", status="GENERATED",
                       created_at=now, updated_at=now),
                VideoPlan(video_plan_id=self.plan_id, lesson_id="LES_000901",
                          student_id="STU_000901", plan_json=json.dumps({
                              "video_plan_id": self.plan_id, "lesson_id": "LES_000901",
                              "student_id": "STU_000901", "title": "Stacks",
                              "scenes": self.scenes, "status": "VALIDATED",
                              "visual_style": "TECHNICAL_SCHEMATIC", "pacing_preset": "DYNAMIC",
                              "input_snapshot": {"source_lesson_id": "LES_000901", "level": 1},
                          }), status="VALIDATED", created_at=now, updated_at=now),
                GenerationJob(generation_job_id=self.job_id, student_id="STU_000901",
                              lesson_id="LES_000901", video_plan_id=self.plan_id,
                              requested_level=1, job_type="VIDEO", status="RENDERING_SCENES",
                              progress_percent=70.0, error_message=None, started_at=now,
                              completed_at=None, created_at=now, updated_at=now),
            ])
            for index, item in enumerate(self.scenes, start=1):
                duration = (1.25, 2.5)[index - 1]
                row = VideoScene(
                    scene_id=item["scene_id"], video_plan_id=self.plan_id,
                    lesson_id="LES_000901", sequence_number=index,
                    purpose=item["purpose"], narration=item["narration"],
                    visual_json=json.dumps(item["visuals"]), target_duration=item["target_duration"],
                    transitions_json=json.dumps(item["transitions"]),
                    emphasis_json=json.dumps(item["emphasis"]), actual_duration=duration,
                    status="AUDIO_GENERATED", created_at=now, updated_at=now,
                )
                db.add(row)
                audio_path = self._audio_path(index)
                audio_path.parent.mkdir(parents=True, exist_ok=True)
                audio_path.write_bytes(b"verified wav fixture")
                db.add(GeneratedAsset(
                    asset_id=f"AST_0090{index}1", student_id="STU_000901",
                    lesson_id="LES_000901", video_plan_id=self.plan_id,
                    scene_id=item["scene_id"], asset_type="AUDIO",
                    file_path=self._audio_relative(index), file_size=audio_path.stat().st_size,
                    created_at=now,
                ))
            db.commit()

    def _audio_relative(self, sequence: int) -> str:
        return (
            f"generated/students/STU_000901/lessons/LES_000901/audio/{self.plan_id}/scenes/"
            f"scene_{sequence:06d}/scene_{sequence:06d}.wav"
        )

    def _audio_path(self, sequence: int) -> Path:
        return resolve_project_path(self._audio_relative(sequence))

    def _render_mock(self):
        calls = []

        def render(scene, output_path, duration, *, initial_visual_state, beat_timing=None,
                   visual_style="CLEAN_EDITORIAL", pacing_preset="BALANCED"):
            calls.append((scene["sequence_number"], duration, dict(initial_visual_state),
                          beat_timing, visual_style, pacing_preset))
            target = Path(output_path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"fixture mp4 bytes")
            return str(target), _outgoing_state_for_scene(scene, initial_visual_state)

        return calls, render

    def _run(self, *, render=None, probe=None, asset_ids=None):
        ids = asset_ids or ["AST_009013", "AST_009014"]
        with patch("backend.video.scene_render_stage.probe_audio_duration", side_effect=_duration_for), \
             patch("backend.video.scene_render_stage._probe_scene_video", side_effect=probe), \
             patch("backend.video.scene_render_stage.render_scene", side_effect=render), \
             patch("backend.video.scene_render_stage.generate_asset_id", side_effect=ids):
            with self.SessionLocal() as db:
                render_or_verify_audio_duration_scenes(db, self.job_id)

    def test_renders_in_order_at_measured_audio_durations_and_carries_state(self):
        calls, render = self._render_mock()
        self._run(render=render, probe=lambda *args: None)
        self.assertEqual([(item[0], item[1]) for item in calls], [(1, 1.25), (2, 2.5)])
        self.assertEqual(calls[0][2], {})
        self.assertIsNone(calls[0][3])
        self.assertEqual(calls[1][2]["carry_label"], self.scenes[0]["visuals"][0]["primitive"])
        self.assertTrue(all(call[4:] == ("TECHNICAL_SCHEMATIC", "DYNAMIC") for call in calls))
        with self.SessionLocal() as db:
            job = db.get(GenerationJob, self.job_id)
            rows = list(db.scalars(select(VideoScene).order_by(VideoScene.sequence_number)))
            videos = list(db.scalars(select(GeneratedAsset).where(GeneratedAsset.asset_type == "VIDEO")))
            self.assertEqual(job.status, "GENERATING_SUBTITLES")
            self.assertEqual([row.status for row in rows], ["RENDERED", "RENDERED"])
            self.assertEqual(len(videos), 2)
            self.assertTrue(all(item.video_plan_id == self.plan_id for item in videos))

    def test_preview_stage_uses_persisted_style_and_pacing_profile(self):
        with self.SessionLocal() as db:
            db.get(GenerationJob, self.job_id).status = "RENDERING_SCENE_PREVIEWS"
            plan = db.get(VideoPlan, self.plan_id)
            stored = json.loads(plan.plan_json)
            stored["visual_style"] = "TECHNICAL_SCHEMATIC"
            stored["pacing_preset"] = "DYNAMIC"
            plan.plan_json = json.dumps(stored)
            for row in db.scalars(select(VideoScene)):
                row.status = "VALIDATED"
                row.actual_duration = None
            db.commit()

        calls = []
        def fake_render(scene, output_path, duration, *, initial_visual_state,
                        visual_style, pacing_preset):
            calls.append((scene["sequence_number"], visual_style, pacing_preset))
            target = Path(output_path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"silent preview fixture")
            return str(target), _outgoing_state_for_scene(scene, initial_visual_state)

        settings = SimpleNamespace(
            project_root=self.project_root, generated_root=self.generated_root,
            ffprobe_path="ffprobe-test-double",
        )
        with patch("backend.video.scene_preview.get_settings", return_value=settings), \
             patch("backend.video.scene_preview.render_scene", side_effect=fake_render), \
             patch("backend.video.scene_preview._probe_preview", return_value=None), \
             patch("backend.video.scene_preview.generate_asset_id",
                   side_effect=["AST_009017", "AST_009018"]), \
             self.SessionLocal() as db:
            with patch("backend.utils.files.get_settings", return_value=settings):
                render_or_verify_scene_previews(db, self.job_id)
        self.assertEqual(calls, [(1, "TECHNICAL_SCHEMATIC", "DYNAMIC"),
                                 (2, "TECHNICAL_SCHEMATIC", "DYNAMIC")])
        self.assertEqual(self._job_status(), "SCENES_RENDERED")

    def test_measured_plan_json_beat_intervals_are_passed_to_renderer(self):
        beat = {
            "narration": self.scenes[0]["narration"],
            "visual_start": 0, "visual_end": 1,
            "emphasis_start": 0, "emphasis_end": 0,
        }
        timing = [{"beat_index": 0, "start_seconds": 0.0, "end_seconds": 1.25}]
        with self.SessionLocal() as db:
            plan = db.get(VideoPlan, self.plan_id)
            stored = json.loads(plan.plan_json)
            stored["scenes"][0]["beats"] = [beat]
            stored["beat_timing"] = {self.scenes[0]["scene_id"]: timing}
            plan.plan_json = json.dumps(stored)
            db.commit()

        calls, render = self._render_mock()
        self._run(render=render, probe=lambda *args: None)
        self.assertEqual(calls[0][0:2], (1, 1.25))
        self.assertEqual(calls[0][3], timing)

    def test_partial_resume_reuses_verified_scene_and_renders_only_missing_output(self):
        with self.SessionLocal() as db:
            job = db.get(GenerationJob, self.job_id)
            plan = db.get(VideoPlan, self.plan_id)
            row = db.get(VideoScene, self.scenes[0]["scene_id"])
            path, relative = _scene_video_location(job, plan, row)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"previous verified output")
            row.status = "RENDERED"
            db.add(GeneratedAsset(
                asset_id="AST_009013", student_id=job.student_id, lesson_id=job.lesson_id,
                video_plan_id=plan.video_plan_id, scene_id=row.scene_id, asset_type="VIDEO",
                file_path=relative, file_size=path.stat().st_size,
                created_at=datetime.now(timezone.utc),
            ))
            db.commit()
        calls, render = self._render_mock()
        self._run(render=render, probe=lambda *args: None, asset_ids=["AST_009014"])
        self.assertEqual([call[0] for call in calls], [2])
        self.assertIn("carry_label", calls[0][2])
        with self.SessionLocal() as db:
            self.assertEqual(db.get(GenerationJob, self.job_id).status, "GENERATING_SUBTITLES")

    def test_missing_audio_asset_fails_before_rendering(self):
        with self.SessionLocal() as db:
            audio = db.scalar(select(GeneratedAsset).where(GeneratedAsset.asset_type == "AUDIO"))
            db.delete(audio)
            db.commit()
        with patch("backend.video.scene_render_stage.render_scene") as render, \
             patch("backend.video.scene_render_stage.probe_audio_duration", return_value=1.25):
            with self.SessionLocal() as db, self.assertRaises(SceneRenderStageError):
                render_or_verify_audio_duration_scenes(db, self.job_id)
        render.assert_not_called()
        self.assertEqual(self._job_status(), "RENDERING_SCENES")

    def test_recorded_audio_with_missing_file_fails_before_rendering(self):
        self._audio_path(1).unlink()
        with patch("backend.video.scene_render_stage.render_scene") as render:
            with self.SessionLocal() as db, self.assertRaises(SceneRenderStageError):
                render_or_verify_audio_duration_scenes(db, self.job_id)
        render.assert_not_called()
        self.assertEqual(self._job_status(), "RENDERING_SCENES")

    def test_corrupt_audio_fails_before_rendering(self):
        with patch("backend.video.scene_render_stage.probe_audio_duration",
                   side_effect=ValueError("invalid WAV")), \
             patch("backend.video.scene_render_stage.render_scene") as render:
            with self.SessionLocal() as db, self.assertRaises(SceneRenderStageError):
                render_or_verify_audio_duration_scenes(db, self.job_id)
        render.assert_not_called()

    def test_audio_metadata_mismatch_fails_before_rendering(self):
        with patch("backend.video.scene_render_stage.probe_audio_duration", return_value=1.8), \
             patch("backend.video.scene_render_stage.render_scene") as render:
            with self.SessionLocal() as db, self.assertRaises(SceneRenderStageError):
                render_or_verify_audio_duration_scenes(db, self.job_id)
        render.assert_not_called()

    def test_audio_ownership_mismatch_fails_before_rendering(self):
        with self.SessionLocal() as db:
            audio = db.scalar(select(GeneratedAsset).where(GeneratedAsset.asset_type == "AUDIO"))
            audio.student_id = "STU_000902"
            db.commit()
        with patch("backend.video.scene_render_stage.probe_audio_duration", return_value=1.25), \
             patch("backend.video.scene_render_stage.render_scene") as render:
            with self.SessionLocal() as db, self.assertRaises(SceneRenderStageError):
                render_or_verify_audio_duration_scenes(db, self.job_id)
        render.assert_not_called()

    def test_invalid_video_probe_preserves_file_without_asset_or_checkpoint(self):
        calls, render = self._render_mock()

        def invalid_probe(*args):
            raise SceneRenderStageError("invalid media")

        with patch("backend.video.scene_render_stage.probe_audio_duration", side_effect=_duration_for), \
             patch("backend.video.scene_render_stage.render_scene", side_effect=render), \
             patch("backend.video.scene_render_stage._probe_scene_video", side_effect=invalid_probe):
            with self.SessionLocal() as db, self.assertRaises(SceneRenderStageError):
                render_or_verify_audio_duration_scenes(db, self.job_id)
        self.assertEqual(len(calls), 1)
        output_path = self.generated_root / "students/STU_000901/lessons/LES_000901/scenes/scene_000001/scene_000001.mp4"
        self.assertTrue(output_path.is_file())
        with self.SessionLocal() as db:
            self.assertEqual(db.get(GenerationJob, self.job_id).status, "RENDERING_SCENES")
            self.assertEqual(db.get(VideoScene, self.scenes[0]["scene_id"]).status, "AUDIO_GENERATED")
            self.assertEqual(db.scalar(select(func.count()).select_from(GeneratedAsset).where(
                GeneratedAsset.asset_type == "VIDEO")), 0)

    def test_unrecorded_output_is_preserved_and_not_adopted(self):
        target = self.generated_root / "students/STU_000901/lessons/LES_000901/scenes/scene_000001/scene_000001.mp4"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"orphan from unknown process")
        contents = target.read_bytes()
        with patch("backend.video.scene_render_stage.probe_audio_duration", side_effect=_duration_for), \
             patch("backend.video.scene_render_stage.render_scene") as render:
            with self.SessionLocal() as db, self.assertRaises(SceneRenderStageError):
                render_or_verify_audio_duration_scenes(db, self.job_id)
        render.assert_not_called()
        self.assertEqual(target.read_bytes(), contents)
        self.assertEqual(self._job_status(), "RENDERING_SCENES")

    def test_preview_asset_path_uses_configured_generated_root(self):
        from backend.video.scene_preview import _preview_location

        custom_root = self.project_root / "generated" / "isolated_output"
        custom_settings = SimpleNamespace(
            project_root=self.project_root,
            generated_root=custom_root,
            ffmpeg_path="ffmpeg-test-double",
            ffprobe_path="ffprobe-test-double",
        )
        with self.SessionLocal() as db:
            job = db.get(GenerationJob, self.job_id)
            plan = db.get(VideoPlan, self.plan_id)
            scene = db.get(VideoScene, self.scenes[0]["scene_id"])
            with patch("backend.video.scene_preview.get_settings", return_value=custom_settings), \
                 patch("backend.utils.files.get_settings", return_value=custom_settings):
                preview_path, preview_relative = _preview_location(job, plan, scene)
                _render_path, rendered_relative = _scene_video_location(job, plan, scene)
                asset = GeneratedAsset(
                    asset_id="AST_009015", student_id=job.student_id,
                    lesson_id=job.lesson_id, video_plan_id=plan.video_plan_id,
                    scene_id=scene.scene_id, asset_type="VIDEO",
                    file_path=preview_relative, file_size=123,
                    created_at=datetime.now(timezone.utc),
                )
                db.add(asset)
                db.commit()
                found = _find_rendered_asset(
                    db, job, plan, scene, rendered_relative,
                )
            self.assertEqual(preview_path, custom_root / "students" / job.student_id
                             / "lessons" / job.lesson_id / "previews" / plan.video_plan_id
                             / "scenes" / "scene_000001" / "scene_000001.mp4")
            # A preview path is allowed alongside the eventual rendered VIDEO,
            # but it is not mistaken for the audio-duration scene output.
            self.assertIsNone(found)

    def test_video_asset_ownership_mismatch_is_rejected(self):
        with self.SessionLocal() as db:
            job = db.get(GenerationJob, self.job_id)
            plan = db.get(VideoPlan, self.plan_id)
            row = db.get(VideoScene, self.scenes[0]["scene_id"])
            path, relative = _scene_video_location(job, plan, row)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"mp4")
            row.status = "RENDERED"
            db.add(GeneratedAsset(
                asset_id="AST_009015", student_id="STU_000902", lesson_id=job.lesson_id,
                video_plan_id=plan.video_plan_id, scene_id=row.scene_id, asset_type="VIDEO",
                file_path=relative, file_size=path.stat().st_size,
                created_at=datetime.now(timezone.utc),
            ))
            db.commit()
        with patch("backend.video.scene_render_stage.probe_audio_duration", side_effect=_duration_for), \
             patch("backend.video.scene_render_stage.render_scene") as render:
            with self.SessionLocal() as db, self.assertRaises(SceneRenderStageError):
                render_or_verify_audio_duration_scenes(db, self.job_id)
        render.assert_not_called()
        self.assertEqual(self._job_status(), "RENDERING_SCENES")

    def test_database_persistence_failure_keeps_file_and_does_not_advance_scene(self):
        _, render = self._render_mock()
        with patch("backend.video.scene_render_stage.probe_audio_duration", side_effect=_duration_for), \
             patch("backend.video.scene_render_stage.render_scene", side_effect=render), \
             patch("backend.video.scene_render_stage._probe_scene_video", return_value=None), \
             patch("backend.video.scene_render_stage.generate_asset_id", return_value="AST_009016"):
            with self.SessionLocal() as db:
                with patch.object(db, "commit", side_effect=SQLAlchemyError("commit failed")):
                    with self.assertRaises(SceneRenderStageError):
                        render_or_verify_audio_duration_scenes(db, self.job_id)
        target = self.generated_root / "students/STU_000901/lessons/LES_000901/scenes/scene_000001/scene_000001.mp4"
        self.assertTrue(target.is_file())
        with self.SessionLocal() as db:
            self.assertEqual(db.get(GenerationJob, self.job_id).status, "RENDERING_SCENES")
            self.assertEqual(db.get(VideoScene, self.scenes[0]["scene_id"]).status, "AUDIO_GENERATED")
            self.assertEqual(db.scalar(select(func.count()).select_from(GeneratedAsset).where(
                GeneratedAsset.asset_type == "VIDEO")), 0)

    def test_checkpoint_commit_failure_does_not_claim_stage_advanced(self):
        _, render = self._render_mock()
        with patch("backend.video.scene_render_stage.probe_audio_duration", side_effect=_duration_for), \
             patch("backend.video.scene_render_stage.render_scene", side_effect=render), \
             patch("backend.video.scene_render_stage._probe_scene_video", return_value=None), \
             patch("backend.video.scene_render_stage.generate_asset_id",
                   side_effect=["AST_009013", "AST_009014"]):
            with self.SessionLocal() as db:
                original_commit = db.commit
                commits = 0

                def fail_checkpoint_commit():
                    nonlocal commits
                    commits += 1
                    if commits == 3:
                        raise SQLAlchemyError("checkpoint commit failed")
                    original_commit()

                with patch.object(db, "commit", side_effect=fail_checkpoint_commit):
                    with self.assertRaises(SQLAlchemyError):
                        render_or_verify_audio_duration_scenes(db, self.job_id)
                db.rollback()
        with self.SessionLocal() as db:
            self.assertEqual(db.get(GenerationJob, self.job_id).status, "RENDERING_SCENES")
            self.assertEqual(
                db.scalar(select(func.count()).select_from(GeneratedAsset).where(
                    GeneratedAsset.asset_type == "VIDEO")),
                2,
            )
            self.assertEqual(
                [row.status for row in db.scalars(
                    select(VideoScene).order_by(VideoScene.sequence_number)
                )],
                ["RENDERED", "RENDERED"],
            )

    def _job_status(self) -> str:
        with self.SessionLocal() as db:
            return db.get(GenerationJob, self.job_id).status


if __name__ == "__main__":
    unittest.main()
