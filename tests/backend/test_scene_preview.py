"""Isolated database tests for preview persistence; rendering/probing are mocked here."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.database.models import (
    Base, GeneratedAsset, GenerationJob, Lesson, Student, VideoPlan, VideoScene,
)
from backend.video.scene_preview import ScenePreviewError, render_or_verify_scene_previews
from backend.video.scene_renderer import _outgoing_state_for_scene
from backend.utils.files import resolve_project_path


def _scene(sequence: int) -> dict:
    return {
        "scene_id": f"SCN_00080{sequence}",
        "sequence_number": sequence,
        "purpose": f"Explain step {sequence}.",
        "narration": f"This is scene {sequence}.",
        "visuals": [],
        "target_duration": float(sequence),
        "transitions": [{"action": "RESET", "primitive_ids": []}],
        "emphasis": [],
    }


class ScenePreviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(
            prefix=".wh-preview-test-", dir=Path(__file__).resolve().parents[2]
        )
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.project_root = self.root / "project"
        self.generated_root = self.project_root / "generated"
        self.generated_root.mkdir(parents=True)
        self.settings = SimpleNamespace(
            project_root=self.project_root,
            generated_root=self.generated_root,
            ffprobe_path="ffprobe-test-double",
        )
        self.settings_patches = [
            patch("backend.video.scene_preview.get_settings", return_value=self.settings),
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
        now = datetime.now(timezone.utc)
        self.scenes = [_scene(1), _scene(2)]
        self.plan_id = "VPL_000801"
        with self.SessionLocal() as db:
            db.add_all([
                Student(student_id="STU_000801", name="Preview", email="preview@test.invalid",
                        password_hash="unused", created_at=now, updated_at=now, is_active=True),
                Lesson(lesson_id="LES_000801", student_id="STU_000801", learning_path_id=None,
                       topic="Preview", title="Preview", level=1, objective="Explain.",
                       original_input="", notes=None, lesson_json="{}", status="GENERATED",
                       created_at=now, updated_at=now),
                VideoPlan(video_plan_id=self.plan_id, lesson_id="LES_000801", student_id="STU_000801",
                          plan_json=json.dumps({
                              "video_plan_id": self.plan_id, "lesson_id": "LES_000801",
                              "student_id": "STU_000801", "title": "Preview plan",
                              "scenes": self.scenes, "status": "VALIDATED",
                              "input_snapshot": {"source_lesson_id": "LES_000801", "level": 1},
                          }), status="VALIDATED", created_at=now, updated_at=now),
                GenerationJob(generation_job_id="JOB_000801", student_id="STU_000801",
                              lesson_id="LES_000801", video_plan_id=self.plan_id, requested_level=1,
                              job_type="VIDEO", status="RENDERING_SCENE_PREVIEWS",
                              progress_percent=10.0, error_message=None, started_at=now,
                              completed_at=None, created_at=now, updated_at=now),
            ])
            for scene in self.scenes:
                db.add(VideoScene(
                    scene_id=scene["scene_id"], video_plan_id=self.plan_id, lesson_id="LES_000801",
                    sequence_number=scene["sequence_number"], purpose=scene["purpose"],
                    narration=scene["narration"], visual_json=json.dumps(scene["visuals"]),
                    target_duration=scene["target_duration"],
                    transitions_json=json.dumps(scene["transitions"]),
                    emphasis_json=json.dumps(scene["emphasis"]), actual_duration=None,
                    status="VALIDATED", created_at=now, updated_at=now,
                ))
            db.commit()

    def _render_mock(self):
        calls = []

        def render(scene, output_path, duration, *, initial_visual_state,
                   visual_style, pacing_preset):
            calls.append((scene["sequence_number"], duration, dict(initial_visual_state)))
            target = Path(output_path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"test-double-mp4")
            return str(target), _outgoing_state_for_scene(scene, initial_visual_state)

        return calls, render

    def _probe_mock(self):
        return patch("backend.video.scene_preview._probe_preview", return_value=None)

    def _replace_scenes(self, scenes):
        with self.SessionLocal() as db:
            plan = db.get(VideoPlan, self.plan_id)
            plan.plan_json = json.dumps({
                "video_plan_id": self.plan_id, "lesson_id": "LES_000801",
                "student_id": "STU_000801", "title": "Preview plan",
                "scenes": scenes, "status": "VALIDATED",
                "input_snapshot": {"source_lesson_id": "LES_000801", "level": 1},
            })
            for row in db.scalars(select(VideoScene).order_by(VideoScene.sequence_number)).all():
                db.delete(row)
            for scene in scenes:
                db.add(VideoScene(
                    scene_id=scene["scene_id"], video_plan_id=self.plan_id, lesson_id="LES_000801",
                    sequence_number=scene["sequence_number"], purpose=scene["purpose"],
                    narration=scene["narration"], visual_json=json.dumps(scene["visuals"]),
                    target_duration=scene["target_duration"],
                    transitions_json=json.dumps(scene["transitions"]),
                    emphasis_json=json.dumps(scene["emphasis"]), actual_duration=None,
                    status="VALIDATED", created_at=datetime.now(timezone.utc),
                    updated_at=datetime.now(timezone.utc),
                ))
            db.commit()

    def test_renders_ordered_scenes_persists_assets_and_advances_only_at_end(self):
        calls, render = self._render_mock()
        with patch("backend.video.scene_preview.render_scene", side_effect=render), self._probe_mock(), \
             patch("backend.video.scene_preview.generate_asset_id", side_effect=["AST_000801", "AST_000802"]):
            with self.SessionLocal() as db:
                render_or_verify_scene_previews(db, "JOB_000801")

        self.assertEqual([(seq, duration) for seq, duration, _ in calls], [(1, 1.0), (2, 2.0)])
        with self.SessionLocal() as db:
            job = db.get(GenerationJob, "JOB_000801")
            assets = db.scalars(select(GeneratedAsset).order_by(GeneratedAsset.scene_id)).all()
            scenes = db.scalars(select(VideoScene).order_by(VideoScene.sequence_number)).all()
            self.assertEqual(job.status, "SCENES_RENDERED")
            self.assertEqual(len(assets), 2)
            self.assertTrue(all(a.asset_type == "VIDEO" and a.video_plan_id == self.plan_id for a in assets))
            self.assertTrue(all(a.student_id == "STU_000801" and a.lesson_id == "LES_000801" for a in assets))
            self.assertTrue(all("previews" in a.file_path and self.plan_id in a.file_path for a in assets))
            self.assertTrue(all(s.status == "VALIDATED" for s in scenes))

    def test_repeated_invocation_reuses_verified_assets_without_overwrite(self):
        calls, render = self._render_mock()
        with patch("backend.video.scene_preview.render_scene", side_effect=render), self._probe_mock(), \
             patch("backend.video.scene_preview.generate_asset_id", side_effect=["AST_000801", "AST_000802"]):
            with self.SessionLocal() as db:
                render_or_verify_scene_previews(db, "JOB_000801")
                render_or_verify_scene_previews(db, "JOB_000801")
        self.assertEqual(len(calls), 2)
        with self.SessionLocal() as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(GeneratedAsset)), 2)

    def test_missing_or_invalid_media_never_marks_checkpoint(self):
        calls, render = self._render_mock()

        def bad_probe(path, expected, executable):
            raise ScenePreviewError("invalid media")

        with patch("backend.video.scene_preview.render_scene", side_effect=render), \
             patch("backend.video.scene_preview._probe_preview", side_effect=bad_probe), \
             patch("backend.video.scene_preview.generate_asset_id", return_value="AST_000801"):
            with self.SessionLocal() as db, self.assertRaises(ScenePreviewError):
                render_or_verify_scene_previews(db, "JOB_000801")
        with self.SessionLocal() as db:
            self.assertEqual(db.get(GenerationJob, "JOB_000801").status, "RENDERING_SCENE_PREVIEWS")
            self.assertEqual(db.scalar(select(func.count()).select_from(GeneratedAsset)), 0)

    def test_mismatched_scene_association_fails_before_render(self):
        with self.SessionLocal() as db:
            row = db.get(VideoScene, "SCN_000802")
            row.lesson_id = "LES_000899"
            db.commit()
        with patch("backend.video.scene_preview.render_scene") as render:
            with self.SessionLocal() as db, self.assertRaises(ScenePreviewError):
                render_or_verify_scene_previews(db, "JOB_000801")
        render.assert_not_called()

    def test_missing_persisted_plan_or_scene_fails_before_render(self):
        with self.SessionLocal() as db:
            db.get(GenerationJob, "JOB_000801").video_plan_id = "VPL_000899"
            db.commit()
        with patch("backend.video.scene_preview.render_scene") as render:
            with self.SessionLocal() as db, self.assertRaises(ScenePreviewError):
                render_or_verify_scene_previews(db, "JOB_000801")
        render.assert_not_called()

        with self.SessionLocal() as db:
            job = db.get(GenerationJob, "JOB_000801")
            job.video_plan_id = self.plan_id
            db.delete(db.get(VideoScene, "SCN_000802"))
            db.commit()
        with patch("backend.video.scene_preview.render_scene") as render:
            with self.SessionLocal() as db, self.assertRaises(ScenePreviewError):
                render_or_verify_scene_previews(db, "JOB_000801")
        render.assert_not_called()

    def test_database_asset_failure_leaves_active_stage_and_unrecorded_file(self):
        calls, render = self._render_mock()
        with patch("backend.video.scene_preview.render_scene", side_effect=render), self._probe_mock(), \
             patch("backend.video.scene_preview.generate_asset_id", return_value="AST_000801"), \
             patch("backend.video.scene_preview.repositories.create_generated_asset", side_effect=RuntimeError("db fail")):
            with self.SessionLocal() as db, self.assertRaises(RuntimeError):
                render_or_verify_scene_previews(db, "JOB_000801")
        with self.SessionLocal() as db:
            self.assertEqual(db.get(GenerationJob, "JOB_000801").status, "RENDERING_SCENE_PREVIEWS")
            self.assertEqual(db.scalar(select(func.count()).select_from(GeneratedAsset)), 0)
        self.assertEqual(len(calls), 1)

    def test_unrecorded_preview_is_not_adopted_or_overwritten(self):
        from backend.video.scene_preview import _preview_location

        orphan_contents = b"unrecorded-file-with-unknown-provenance"
        with self.SessionLocal() as db:
            job = db.get(GenerationJob, "JOB_000801")
            plan = db.get(VideoPlan, self.plan_id)
            first = db.get(VideoScene, "SCN_000801")
            orphan, _ = _preview_location(job, plan, first)
            orphan.parent.mkdir(parents=True, exist_ok=True)
            orphan.write_bytes(orphan_contents)
        with patch("backend.video.scene_preview.render_scene") as render_spy:
            with self.SessionLocal() as db, self.assertRaises(ScenePreviewError):
                render_or_verify_scene_previews(db, "JOB_000801")
        render_spy.assert_not_called()
        self.assertEqual(orphan.read_bytes(), orphan_contents)
        with self.SessionLocal() as db:
            self.assertEqual(db.get(GenerationJob, "JOB_000801").status, "RENDERING_SCENE_PREVIEWS")
            self.assertEqual(db.scalar(select(func.count()).select_from(GeneratedAsset)), 0)

    def test_partial_resume_reuses_recorded_preview_and_renders_only_missing_scene(self):
        from backend.video.scene_preview import _preview_location

        existing_contents = b"previously-verified-preview"
        with self.SessionLocal() as db:
            job = db.get(GenerationJob, "JOB_000801")
            plan = db.get(VideoPlan, self.plan_id)
            first = db.get(VideoScene, "SCN_000801")
            existing_path, relative = _preview_location(job, plan, first)
            existing_path.parent.mkdir(parents=True, exist_ok=True)
            existing_path.write_bytes(existing_contents)
            db.add(GeneratedAsset(
                asset_id="AST_000801", student_id=job.student_id, lesson_id=job.lesson_id,
                video_plan_id=plan.video_plan_id, scene_id=first.scene_id, asset_type="VIDEO",
                file_path=relative, file_size=len(existing_contents),
                created_at=datetime.now(timezone.utc),
            ))
            db.commit()

        calls, render = self._render_mock()
        with patch("backend.video.scene_preview.render_scene", side_effect=render), self._probe_mock(), \
             patch("backend.video.scene_preview.generate_asset_id", return_value="AST_000802"):
            with self.SessionLocal() as db:
                render_or_verify_scene_previews(db, "JOB_000801")
        self.assertEqual([call[0] for call in calls], [2])
        self.assertEqual(existing_path.read_bytes(), existing_contents)
        with self.SessionLocal() as db:
            self.assertEqual(db.get(GenerationJob, "JOB_000801").status, "SCENES_RENDERED")
            self.assertEqual(db.scalar(select(func.count()).select_from(GeneratedAsset)), 2)

    def test_preview_sequence_passes_carry_state_between_rendered_scenes(self):
        first, second = _scene(1), _scene(2)
        primitive = {
            "type": "TEXT", "id": "text_1", "data": {"text": "Carry this"},
            "target": None, "position": {}, "style": {}, "animation": {"kind": "FADE_IN"},
            "duration": 0.2,
        }
        first["visuals"] = [{"operation": "CREATE", "primitive": primitive}]
        first["transitions"] = [{"action": "CARRY", "primitive_ids": ["text_1"]}]
        second["visuals"] = [{"operation": "REMOVE", "id": "text_1"}]
        self._replace_scenes([first, second])
        calls, render = self._render_mock()
        with patch("backend.video.scene_preview.render_scene", side_effect=render), self._probe_mock(), \
             patch("backend.video.scene_preview.generate_asset_id", side_effect=["AST_000801", "AST_000802"]):
            with self.SessionLocal() as db:
                render_or_verify_scene_previews(db, "JOB_000801")
        self.assertEqual(calls[0][2], {})
        self.assertIn("text_1", calls[1][2])
        self.assertEqual(calls[1][2]["text_1"], primitive)

    def test_unsupported_primitive_fails_before_any_file_is_rendered(self):
        graph = {
            "type": "GRAPH", "id": "graph_1",
            "data": {"directed": False, "nodes": [{"node_id": "n1", "label": "Node"}], "edges": []},
            "target": None, "position": {}, "style": {}, "animation": {}, "duration": 1.0,
        }
        scenes = [dict(self.scenes[0]), dict(self.scenes[1])]
        scenes[0]["visuals"] = [{"operation": "CREATE", "primitive": graph}]
        with self.SessionLocal() as db:
            plan = db.get(VideoPlan, self.plan_id)
            plan.plan_json = json.dumps({
                "video_plan_id": self.plan_id, "lesson_id": "LES_000801",
                "student_id": "STU_000801", "title": "Preview plan",
                "scenes": scenes, "status": "VALIDATED",
                "input_snapshot": {"source_lesson_id": "LES_000801", "level": 1},
            })
            row = db.get(VideoScene, "SCN_000801")
            row.visual_json = json.dumps(scenes[0]["visuals"])
            db.commit()
        with patch("backend.video.scene_preview.render_scene") as render:
            with self.SessionLocal() as db, self.assertRaises(ScenePreviewError):
                render_or_verify_scene_previews(db, "JOB_000801")
        render.assert_not_called()

    def test_invalid_job_state_is_rejected_by_preview_service(self):
        with self.SessionLocal() as db:
            job = db.get(GenerationJob, "JOB_000801")
            job.status = "PLANNING"
            db.commit()
        with self.SessionLocal() as db, self.assertRaises(ScenePreviewError):
            render_or_verify_scene_previews(db, "JOB_000801")

    @unittest.skipUnless(os.environ.get("WH_RUN_REAL_PREVIEW_SMOKE") == "1",
                         "opt-in real Manim/FFmpeg preview smoke test")
    def test_real_manim_preview_smoke(self):
        """Optional real render; normal tests never call external services."""
        output_name = os.environ.get("WH_PREVIEW_SMOKE_OUTPUT")
        self.assertTrue(output_name, "WH_PREVIEW_SMOKE_OUTPUT must name a temporary MP4 path")
        ffmpeg = shutil.which("ffmpeg")
        ffprobe = shutil.which("ffprobe")
        self.assertTrue(ffmpeg and ffprobe, "FFmpeg and FFprobe must be available for this opt-in test")
        self.settings.ffprobe_path = ffprobe

        scene = _scene(1)
        scene["visuals"] = [{
            "operation": "CREATE",
            "primitive": {
                "type": "TEXT", "id": "preview_label_1",
                "data": {"text": "WH silent preview"}, "target": None,
                "position": {}, "style": {}, "animation": {"kind": "NONE"},
                "duration": 0.1,
            },
        }]
        scene["transitions"] = [{"action": "RESET", "primitive_ids": []}]
        self._replace_scenes([scene])
        with patch("backend.video.scene_preview.generate_asset_id", return_value="AST_000801"):
            with self.SessionLocal() as db:
                render_or_verify_scene_previews(db, "JOB_000801")

        with self.SessionLocal() as db:
            job = db.get(GenerationJob, "JOB_000801")
            asset = db.scalar(select(GeneratedAsset).where(GeneratedAsset.scene_id == scene["scene_id"]))
            self.assertEqual(job.status, "SCENES_RENDERED")
            self.assertIsNotNone(asset)
            source = resolve_project_path(asset.file_path)
            self.assertGreater(source.stat().st_size, 0)
            _probe_command = [ffprobe, "-v", "error", "-show_entries",
                              "format=duration:stream=codec_type,codec_name,width,height,avg_frame_rate",
                              "-of", "json", str(source)]
            metadata = json.loads(subprocess.run(
                _probe_command, capture_output=True, text=True, check=True, timeout=30,
            ).stdout)
            self.assertTrue(any(item.get("codec_type") == "video" for item in metadata["streams"]))
            self.assertFalse(any(item.get("codec_type") == "audio" for item in metadata["streams"]))

            destination = Path(output_name).resolve()
            destination.parent.mkdir(parents=True, exist_ok=True)
            self.assertFalse(destination.exists(), "refusing to overwrite smoke-test output")
            shutil.copy2(source, destination)
            frame = destination.with_suffix(".png")
            subprocess.run([
                ffmpeg, "-v", "error", "-y", "-ss", "0.5", "-i", str(destination),
                "-frames:v", "1", str(frame),
            ], check=True, timeout=30)
            self.assertGreater(frame.stat().st_size, 0)
            print("REAL_PREVIEW_SMOKE=" + json.dumps({
                "mp4": str(destination), "frame": str(frame), "metadata": metadata,
            }, sort_keys=True))


if __name__ == "__main__":
    unittest.main()
