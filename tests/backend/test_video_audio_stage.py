"""Deterministic audio-stage tests; the SAPI provider boundary is mocked."""
from __future__ import annotations

import json
import tempfile
import unittest
import wave
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.database.models import (
    Base, GeneratedAsset, GenerationJob, Lesson, Student, VideoPlan, VideoScene,
)
from backend.utils.files import resolve_project_path
from backend.video.audio_stage import AudioStageError, generate_or_verify_scene_audio
from backend.video.tts_engine import AudioGenerationError


def _scene(scene_id: str, sequence: int) -> dict:
    return {
        "scene_id": scene_id,
        "sequence_number": sequence,
        "purpose": f"Explain step {sequence}.",
        "narration": f"Narration for step {sequence}.",
        "visuals": [],
        "target_duration": 2.0,
        "transitions": [{"action": "RESET", "primitive_ids": []}],
        "emphasis": [],
    }


class VideoAudioStageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.root = Path(self.temp.name)
        self.generated = self.root / "generated"
        self.settings = SimpleNamespace(
            project_root=self.root, generated_root=self.generated,
            ffprobe_path="ffprobe",
        )
        self.settings_patches = [
            patch("backend.utils.files.get_settings", return_value=self.settings),
            patch("backend.video.audio_stage.get_settings", return_value=self.settings),
        ]
        for item in self.settings_patches:
            item.start()

        self.engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        Base.metadata.create_all(self.engine)
        self.SessionLocal = sessionmaker(bind=self.engine, class_=Session, expire_on_commit=False)
        now = datetime.now(timezone.utc)
        self.plan_scenes = [_scene("SCN_000801", 1), _scene("SCN_000802", 2)]
        with self.SessionLocal() as db:
            db.add(Student(
                student_id="STU_000801", name="Audio Test", email="audio@example.test",
                password_hash="unused", created_at=now, updated_at=now, is_active=True,
            ))
            db.add(Lesson(
                lesson_id="LES_000801", student_id="STU_000801", learning_path_id=None,
                topic="Stacks", title="Stacks", level=2, objective="Explain stacks.",
                original_input="", notes=None, lesson_json="{}", status="GENERATED",
                created_at=now, updated_at=now,
            ))
            db.add(VideoPlan(
                video_plan_id="VPL_000801", lesson_id="LES_000801", student_id="STU_000801",
                plan_json=json.dumps({
                    "video_plan_id": "VPL_000801", "lesson_id": "LES_000801",
                    "student_id": "STU_000801", "title": "Stacks", "status": "VALIDATED",
                    "input_snapshot": {"source_lesson_id": "LES_000801", "level": 2},
                    "scenes": self.plan_scenes,
                }), status="VALIDATED", created_at=now, updated_at=now,
            ))
            db.add(GenerationJob(
                generation_job_id="JOB_000801", student_id="STU_000801",
                lesson_id="LES_000801", video_plan_id="VPL_000801", requested_level=None,
                job_type="VIDEO", status="GENERATING_AUDIO", progress_percent=60.0,
                error_message=None, started_at=now, completed_at=None,
                created_at=now, updated_at=now,
            ))
            for item in self.plan_scenes:
                db.add(VideoScene(
                    scene_id=item["scene_id"], video_plan_id="VPL_000801",
                    lesson_id="LES_000801", sequence_number=item["sequence_number"],
                    purpose=item["purpose"], narration=item["narration"],
                    visual_json="[]", target_duration=item["target_duration"],
                    transitions_json=json.dumps(item["transitions"]),
                    emphasis_json="[]", actual_duration=None, status="VALIDATED",
                    created_at=now, updated_at=now,
                ))
            db.commit()

    def tearDown(self):
        Base.metadata.drop_all(self.engine)
        self.engine.dispose()
        for item in reversed(self.settings_patches):
            item.stop()
        self.temp.cleanup()

    def _wav(self, relative_path: str, frames: int = 8000) -> Path:
        path = resolve_project_path(relative_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(path), "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(8000)
            wav.writeframes(b"\0\0" * frames)
        return path

    def _mock_generate(self, scene_id, narration, output_path):
        path = self._wav(output_path)
        return {"audio_path": output_path, "actual_duration": 1.0}

    def _make_first_scene_two_beats(self):
        beats = [
            {"narration": "The stack starts empty.", "visual_start": 0, "visual_end": 1,
             "emphasis_start": 0, "emphasis_end": 0},
            {"narration": "Push A onto the top.", "visual_start": 1, "visual_end": 2,
             "emphasis_start": 0, "emphasis_end": 0},
        ]
        visuals = [
            {"operation": "CREATE", "primitive": {
                "type": "STACK", "id": "stack_1", "data": {"items": []}, "target": None,
                "position": {}, "style": {}, "animation": {"kind": "FADE_IN"}, "duration": 0.5,
            }},
            {"operation": "STACK_ACTION", "id": "stack_1", "action": "PUSH",
             "before_items": [], "item": "A", "after_items": ["A"]},
        ]
        with self.SessionLocal() as db:
            plan = db.get(VideoPlan, "VPL_000801")
            payload = json.loads(plan.plan_json)
            payload["scenes"][0].update({
                "narration": "The stack starts empty. Push A onto the top.",
                "visuals": visuals,
                "beats": beats,
            })
            plan.plan_json = json.dumps(payload)
            row = db.get(VideoScene, "SCN_000801")
            row.narration = payload["scenes"][0]["narration"]
            row.visual_json = json.dumps(visuals)
            db.commit()

    def _call(self, generate=None):
        with patch("backend.video.audio_stage.probe_audio_duration", return_value=1.0), \
             patch("backend.video.audio_stage.generate_audio", side_effect=generate or self._mock_generate) as tts, \
             patch("backend.video.audio_stage.generate_asset_id", side_effect=["AST_009001", "AST_009002"]):
            with self.SessionLocal() as db:
                generate_or_verify_scene_audio(db, "JOB_000801")
            return tts

    def _job(self):
        with self.SessionLocal() as db:
            return db.get(GenerationJob, "JOB_000801")

    def _record_audio_asset(self, *, file_path: str, file_size: int) -> None:
        now = datetime.now(timezone.utc)
        with self.SessionLocal() as db:
            scene = db.get(VideoScene, "SCN_000801")
            scene.status = "AUDIO_GENERATED"
            scene.actual_duration = 1.0
            db.add(GeneratedAsset(
                asset_id="AST_000801", student_id="STU_000801", lesson_id="LES_000801",
                video_plan_id="VPL_000801", scene_id="SCN_000801", asset_type="AUDIO",
                file_path=file_path, file_size=file_size, created_at=now,
            ))
            db.commit()

    def test_generates_plan_scoped_audio_persists_ownership_and_advances_only_after_full_set(self):
        tts = self._call()
        self.assertEqual(tts.call_count, 2)
        self.assertEqual(self._job().status, "RENDERING_SCENES")
        with self.SessionLocal() as db:
            scenes = list(db.scalars(select(VideoScene).order_by(VideoScene.sequence_number)))
            assets = list(db.scalars(select(GeneratedAsset).order_by(GeneratedAsset.scene_id)))
            self.assertEqual([scene.status for scene in scenes], ["AUDIO_GENERATED"] * 2)
            self.assertEqual([scene.actual_duration for scene in scenes], [1.0, 1.0])
            self.assertEqual(len(assets), 2)
            for asset in assets:
                self.assertEqual(asset.asset_type, "AUDIO")
                self.assertEqual(asset.student_id, "STU_000801")
                self.assertEqual(asset.lesson_id, "LES_000801")
                self.assertEqual(asset.video_plan_id, "VPL_000801")
                self.assertIn("VPL_000801", asset.file_path)
                self.assertEqual(asset.file_size, resolve_project_path(asset.file_path).stat().st_size)

    def test_partial_recovery_reuses_verified_scene_and_generates_only_missing_scene(self):
        relative = "generated/students/STU_000801/lessons/LES_000801/audio/VPL_000801/scenes/scene_000001/scene_000001.wav"
        path = self._wav(relative)
        now = datetime.now(timezone.utc)
        with self.SessionLocal() as db:
            scene = db.get(VideoScene, "SCN_000801")
            scene.status = "AUDIO_GENERATED"
            scene.actual_duration = 1.0
            db.add(GeneratedAsset(
                asset_id="AST_000801", student_id="STU_000801", lesson_id="LES_000801",
                video_plan_id="VPL_000801", scene_id="SCN_000801", asset_type="AUDIO",
                file_path=relative, file_size=path.stat().st_size, created_at=now,
            ))
            db.commit()
        tts = self._call()
        self.assertEqual(tts.call_count, 1)
        self.assertEqual(tts.call_args.args[0], "SCN_000802")
        self.assertEqual(self._job().status, "RENDERING_SCENES")

    def test_measured_beats_concatenate_into_one_scene_audio_and_persist_intervals(self):
        self._make_first_scene_two_beats()

        def measured(path):
            return 2.0 if Path(path).name in {"combined.wav", "scene_000001.wav"} else 1.0

        with patch("backend.video.audio_stage.probe_audio_duration", side_effect=measured), \
             patch("backend.video.audio_stage.generate_audio", side_effect=self._mock_generate) as tts, \
             patch("backend.video.audio_stage.generate_asset_id", side_effect=["AST_009001", "AST_009002"]):
            with self.SessionLocal() as db:
                generate_or_verify_scene_audio(db, "JOB_000801")

        self.assertEqual(tts.call_count, 3)  # two beats, then one legacy scene
        self.assertEqual([call.args[1] for call in tts.call_args_list], [
            "The stack starts empty.", "Push A onto the top.", "Narration for step 2."
        ])
        with self.SessionLocal() as db:
            plan = db.get(VideoPlan, "VPL_000801")
            timing = json.loads(plan.plan_json)["beat_timing"]["SCN_000801"]
            self.assertEqual(timing, [
                {"beat_index": 0, "start_seconds": 0.0, "end_seconds": 1.0},
                {"beat_index": 1, "start_seconds": 1.0, "end_seconds": 2.0},
            ])
            scene_audio = db.get(VideoScene, "SCN_000801")
            self.assertEqual(scene_audio.actual_duration, 2.0)
            audio_rows = list(db.scalars(select(GeneratedAsset).where(
                GeneratedAsset.scene_id == "SCN_000801", GeneratedAsset.asset_type == "AUDIO"
            )))
            self.assertEqual(len(audio_rows), 1)
            with wave.open(str(resolve_project_path(audio_rows[0].file_path)), "rb") as wav:
                self.assertEqual(wav.getnframes() / wav.getframerate(), 2.0)

    def test_partial_beat_recovery_reuses_verified_combined_asset_without_repeating_tts(self):
        self._make_first_scene_two_beats()
        calls = []

        def fail_second_scene(scene_id, narration, output_path):
            calls.append(narration)
            if narration == "Narration for step 2.":
                raise AudioGenerationError("simulated local TTS failure")
            return self._mock_generate(scene_id, narration, output_path)

        def measured(path):
            return 2.0 if Path(path).name in {"combined.wav", "scene_000001.wav"} else 1.0

        with patch("backend.video.audio_stage.probe_audio_duration", side_effect=measured), \
             patch("backend.video.audio_stage.generate_audio", side_effect=fail_second_scene), \
             patch("backend.video.audio_stage.generate_asset_id", return_value="AST_009001"), \
             self.SessionLocal() as db:
            with self.assertRaises(AudioStageError):
                generate_or_verify_scene_audio(db, "JOB_000801")
        self.assertEqual(calls, ["The stack starts empty.", "Push A onto the top.", "Narration for step 2."])
        self.assertEqual(self._job().status, "GENERATING_AUDIO")

        calls.clear()
        with patch("backend.video.audio_stage.probe_audio_duration", side_effect=measured), \
             patch("backend.video.audio_stage.generate_audio", side_effect=self._mock_generate) as tts, \
             patch("backend.video.audio_stage.generate_asset_id", return_value="AST_009002"), \
             self.SessionLocal() as db:
            generate_or_verify_scene_audio(db, "JOB_000801")
        self.assertEqual(tts.call_count, 1)
        self.assertEqual(tts.call_args.args[1], "Narration for step 2.")
        self.assertEqual(self._job().status, "RENDERING_SCENES")

    def test_orphan_file_is_preserved_and_not_adopted(self):
        relative = "generated/students/STU_000801/lessons/LES_000801/audio/VPL_000801/scenes/scene_000001/scene_000001.wav"
        path = self._wav(relative)
        original = path.read_bytes()
        with patch("backend.video.audio_stage.generate_audio") as tts, self.SessionLocal() as db:
            with self.assertRaisesRegex(AudioStageError, "unrecorded"):
                generate_or_verify_scene_audio(db, "JOB_000801")
            tts.assert_not_called()
        self.assertEqual(path.read_bytes(), original)
        with self.SessionLocal() as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(GeneratedAsset)), 0)
        self.assertEqual(self._job().status, "GENERATING_AUDIO")

    def test_wrong_asset_owner_is_rejected_without_replacing_file(self):
        relative = "generated/students/STU_000801/lessons/LES_000801/audio/VPL_000801/scenes/scene_000001/scene_000001.wav"
        path = self._wav(relative)
        now = datetime.now(timezone.utc)
        with self.SessionLocal() as db:
            scene = db.get(VideoScene, "SCN_000801")
            scene.status, scene.actual_duration = "AUDIO_GENERATED", 1.0
            db.add(GeneratedAsset(
                asset_id="AST_000801", student_id="STU_000802", lesson_id="LES_000801",
                video_plan_id="VPL_000801", scene_id="SCN_000801", asset_type="AUDIO",
                file_path=relative, file_size=path.stat().st_size, created_at=now,
            ))
            db.commit()
        original = path.read_bytes()
        with self.SessionLocal() as db:
            with self.assertRaises(AudioStageError):
                generate_or_verify_scene_audio(db, "JOB_000801")
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(self._job().status, "GENERATING_AUDIO")

    def test_duplicate_audio_assets_for_one_scene_block_checkpoint(self):
        relative = "generated/students/STU_000801/lessons/LES_000801/audio/VPL_000801/scenes/scene_000001/scene_000001.wav"
        path = self._wav(relative)
        self._record_audio_asset(file_path=relative, file_size=path.stat().st_size)
        now = datetime.now(timezone.utc)
        with self.SessionLocal() as db:
            db.add(GeneratedAsset(
                asset_id="AST_000802", student_id="STU_000801", lesson_id="LES_000801",
                video_plan_id="VPL_000801", scene_id="SCN_000801", asset_type="AUDIO",
                file_path=relative, file_size=path.stat().st_size, created_at=now,
            ))
            db.commit()

        with patch("backend.video.audio_stage.generate_audio") as tts, self.SessionLocal() as db:
            with self.assertRaisesRegex(AudioStageError, "Duplicate audio asset"):
                generate_or_verify_scene_audio(db, "JOB_000801")
            tts.assert_not_called()
        self.assertEqual(self._job().status, "GENERATING_AUDIO")

    def test_recorded_audio_with_missing_file_blocks_checkpoint(self):
        relative = "generated/students/STU_000801/lessons/LES_000801/audio/VPL_000801/scenes/scene_000001/scene_000001.wav"
        expected = resolve_project_path(relative)
        expected.parent.mkdir(parents=True, exist_ok=True)
        self._record_audio_asset(file_path=relative, file_size=123)

        with self.SessionLocal() as db:
            with self.assertRaisesRegex(AudioStageError, "missing or empty"):
                generate_or_verify_scene_audio(db, "JOB_000801")
        self.assertFalse(expected.exists())
        self.assertEqual(self._job().status, "GENERATING_AUDIO")

    def test_recorded_corrupt_wav_blocks_checkpoint_without_regeneration(self):
        relative = "generated/students/STU_000801/lessons/LES_000801/audio/VPL_000801/scenes/scene_000001/scene_000001.wav"
        path = resolve_project_path(relative)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"not a WAV file")
        self._record_audio_asset(file_path=relative, file_size=path.stat().st_size)

        with patch("backend.video.audio_stage.generate_audio") as tts, self.SessionLocal() as db:
            with self.assertRaises(AudioGenerationError):
                generate_or_verify_scene_audio(db, "JOB_000801")
            tts.assert_not_called()
        self.assertEqual(self._job().status, "GENERATING_AUDIO")

    def test_persisted_duration_mismatch_blocks_checkpoint(self):
        relative = "generated/students/STU_000801/lessons/LES_000801/audio/VPL_000801/scenes/scene_000001/scene_000001.wav"
        path = self._wav(relative)
        self._record_audio_asset(file_path=relative, file_size=path.stat().st_size)
        with self.SessionLocal() as db:
            scene = db.get(VideoScene, "SCN_000801")
            scene.actual_duration = 1.25
            db.commit()

        with patch("backend.video.audio_stage.probe_audio_duration", return_value=1.0), \
             patch("backend.video.audio_stage.generate_audio") as tts, self.SessionLocal() as db:
            with self.assertRaisesRegex(AudioStageError, "durations disagree"):
                generate_or_verify_scene_audio(db, "JOB_000801")
            tts.assert_not_called()
        self.assertEqual(self._job().status, "GENERATING_AUDIO")

    def test_database_commit_failure_does_not_persist_scene_or_advance_checkpoint(self):
        def fail_commit(_session):
            raise RuntimeError("simulated commit failure")

        with patch("backend.video.audio_stage.probe_audio_duration", return_value=1.0), \
             patch("backend.video.audio_stage.generate_audio", side_effect=self._mock_generate), \
             patch("sqlalchemy.orm.Session.commit", autospec=True, side_effect=fail_commit):
            with self.SessionLocal() as db:
                with self.assertRaisesRegex(AudioStageError, "persisted safely"):
                    generate_or_verify_scene_audio(db, "JOB_000801")

        self.assertEqual(self._job().status, "GENERATING_AUDIO")
        with self.SessionLocal() as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(GeneratedAsset)), 0)
            scene = db.get(VideoScene, "SCN_000801")
            self.assertEqual(scene.status, "VALIDATED")
            self.assertIsNone(scene.actual_duration)

    def test_audio_generation_requires_persisted_asset_before_checkpoint_advance(self):
        def bad_result(scene_id, narration, output_path):
            self._wav(output_path)
            return {"audio_path": output_path, "actual_duration": 4.0}
        with self.assertRaises(AudioStageError):
            self._call(generate=bad_result)
        self.assertEqual(self._job().status, "GENERATING_AUDIO")
        with self.SessionLocal() as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(GeneratedAsset)), 0)
            scene = db.get(VideoScene, "SCN_000801")
            self.assertEqual(scene.status, "VALIDATED")
            self.assertIsNone(scene.actual_duration)

    def test_asset_and_scene_persistence_failure_rolls_back_database_and_leaves_orphan(self):
        with patch("backend.video.audio_stage.probe_audio_duration", return_value=1.0), \
             patch("backend.video.audio_stage.generate_audio", side_effect=self._mock_generate), \
             patch("backend.video.audio_stage.generate_asset_id", return_value="AST_009001"), \
             patch("backend.video.audio_stage.repositories.create_generated_asset", side_effect=RuntimeError("db")):
            with self.SessionLocal() as db:
                with self.assertRaisesRegex(AudioStageError, "persisted safely"):
                    generate_or_verify_scene_audio(db, "JOB_000801")
        self.assertEqual(self._job().status, "GENERATING_AUDIO")
        with self.SessionLocal() as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(GeneratedAsset)), 0)
            self.assertEqual(db.get(VideoScene, "SCN_000801").status, "VALIDATED")
        # A later attempt must not overwrite or adopt that crash-window output.
        with self.SessionLocal() as db:
            with self.assertRaisesRegex(AudioStageError, "unrecorded"):
                generate_or_verify_scene_audio(db, "JOB_000801")

    def test_worker_step_reverifies_preview_checkpoint_then_advances_audio_stage(self):
        from backend.jobs.generation_job import _run_video_generation_job_step

        with self.SessionLocal() as db:
            job = db.get(GenerationJob, "JOB_000801")
            job.status = "SCENES_RENDERED"
            db.commit()
        worker_session_patch = patch(
            "backend.jobs.generation_job.get_db_session", side_effect=self.SessionLocal
        )
        preview_patch = patch("backend.jobs.generation_job.render_or_verify_scene_previews")
        tts_patch = patch(
            "backend.video.audio_stage.generate_audio", side_effect=self._mock_generate
        )
        ids_patch = patch(
            "backend.video.audio_stage.generate_asset_id",
            side_effect=["AST_009001", "AST_009002"],
        )
        probe_patch = patch("backend.video.audio_stage.probe_audio_duration", return_value=1.0)
        worker_session_patch.start()
        preview_mock = preview_patch.start()
        tts_mock = tts_patch.start()
        ids_patch.start()
        probe_patch.start()
        try:
            _run_video_generation_job_step("JOB_000801")
        finally:
            for item in reversed((worker_session_patch, preview_patch, tts_patch, ids_patch, probe_patch)):
                item.stop()
        preview_mock.assert_called_once_with(unittest.mock.ANY, "JOB_000801")
        self.assertTrue(tts_mock.called)
        self.assertEqual(self._job().status, "RENDERING_SCENES")

    def test_worker_records_safe_failure_when_tts_generation_fails(self):
        from backend.jobs.generation_job import run_video_generation_job

        with self.SessionLocal() as db:
            db.get(GenerationJob, "JOB_000801").status = "SCENES_RENDERED"
            db.commit()
        patches = [
            patch("backend.jobs.generation_job.get_db_session", side_effect=self.SessionLocal),
            patch("backend.jobs.generation_job.render_or_verify_scene_previews"),
            patch("backend.video.audio_stage.generate_audio", side_effect=RuntimeError("provider detail")),
        ]
        for item in patches:
            item.start()
        try:
            run_video_generation_job("JOB_000801")
        finally:
            for item in reversed(patches):
                item.stop()
        job = self._job()
        self.assertEqual(job.status, "FAILED")
        self.assertEqual(job.error_message, "VIDEO_GENERATION_FAILED")
        with self.SessionLocal() as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(GeneratedAsset)), 0)


if __name__ == "__main__":
    unittest.main()
