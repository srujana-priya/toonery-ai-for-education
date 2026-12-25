"""Deterministic media-probe tests for synchronization validation."""
from __future__ import annotations

import json
import tempfile
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from backend.video.synchronizer import SceneSynchronizationError, synchronize_scene
from backend.video.subtitle_generator import build_srt


class SceneSynchronizerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix=".wh-sync-", dir=Path.cwd())
        self.addCleanup(self.temp.cleanup)
        self.project_root = Path(self.temp.name) / "project"
        self.generated_root = self.project_root / "generated"
        self.generated_root.mkdir(parents=True)
        self.settings = SimpleNamespace(
            project_root=self.project_root,
            generated_root=self.generated_root,
            ffmpeg_path="ffmpeg-test",
            ffprobe_path="ffprobe-test",
        )
        for target in (
            "backend.video.synchronizer.get_settings",
            "backend.utils.files.get_settings",
        ):
            p = patch(target, return_value=self.settings)
            p.start()
            self.addCleanup(p.stop)

        self.audio_relative = "generated/students/STU_000111/lessons/LES_000111/audio/VPL_000111/scenes/scene_000001/scene_000001.wav"
        self.video_relative = "generated/students/STU_000111/lessons/LES_000111/scenes/scene_000001/scene_000001.mp4"
        self.subtitle_relative = "generated/students/STU_000111/lessons/LES_000111/scenes/scene_000001/scene_000001.srt"
        self.audio_path = self.project_root / self.audio_relative
        self.video_path = self.project_root / self.video_relative
        self.subtitle_path = self.project_root / self.subtitle_relative
        self.audio_path.parent.mkdir(parents=True, exist_ok=True)
        self.video_path.parent.mkdir(parents=True, exist_ok=True)
        self.subtitle_path.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(self.audio_path), "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(8000)
            audio.writeframes(b"\0\0" * 8000)
        self.video_path.write_bytes(b"test mp4 bytes")
        self.subtitle_path.write_text(build_srt("Narration cue.", 1.0), encoding="utf-8")
        self.scene = {
            "scene_id": "SCN_000111",
            "sequence_number": 1,
            "purpose": "Verify synchronized media.",
            "narration": "Narration cue.",
            "visuals": [],
            "target_duration": 0.8,
            "transitions": [{"action": "RESET", "primitive_ids": []}],
            "emphasis": [],
            "actual_duration": 1.0,
            "status": "RENDERED",
        }
        self.audio_info = {"audio_path": self.audio_relative, "measured_duration": 1.0}
        self.video_duration = 1.0
        self.audio_duration = 1.0
        self.decode_returncode = 0
        self.probe_returncode = 0
        self.runner = patch("backend.video.synchronizer.subprocess.run", side_effect=self._run)
        self.runner.start()
        self.addCleanup(self.runner.stop)

    def _run(self, command, **_kwargs):
        if command[0] == "ffprobe-test":
            path = Path(command[-1])
            if self.probe_returncode:
                return SimpleNamespace(returncode=self.probe_returncode, stdout="{}")
            if path.suffix == ".wav":
                payload = {
                    "format": {"duration": str(self.audio_duration)},
                    "streams": [{"codec_type": "audio"}],
                }
            else:
                payload = {
                    "format": {"duration": str(self.video_duration)},
                    "streams": [{"codec_type": "video", "avg_frame_rate": "30/1"}],
                }
            return SimpleNamespace(returncode=0, stdout=json.dumps(payload))
        return SimpleNamespace(returncode=self.decode_returncode, stdout="", stderr="")

    def test_returns_existing_paths_after_audio_video_and_srt_verify(self):
        result = synchronize_scene(
            self.scene, self.audio_info, self.video_relative, self.subtitle_relative,
        )
        self.assertEqual(result, {
            "scene_id": "SCN_000111",
            "video_path": self.video_relative,
            "audio_path": self.audio_relative,
            "subtitle_path": self.subtitle_relative,
            "actual_duration": 1.0,
            "synchronized": True,
        })
        self.assertEqual(self.video_path.read_bytes(), b"test mp4 bytes")

    def test_audio_duration_must_match_both_supplied_and_persisted_values(self):
        self.audio_duration = 1.06
        with self.assertRaises(SceneSynchronizationError):
            synchronize_scene(self.scene, self.audio_info, self.video_relative, self.subtitle_relative)

    def test_video_duration_uses_probed_frame_tolerance(self):
        self.video_duration = 1.04
        with self.assertRaises(SceneSynchronizationError):
            synchronize_scene(self.scene, self.audio_info, self.video_relative, self.subtitle_relative)

    def test_missing_media_and_failed_decode_are_rejected(self):
        self.audio_path.unlink()
        with self.assertRaises(SceneSynchronizationError):
            synchronize_scene(self.scene, self.audio_info, self.video_relative, self.subtitle_relative)
        with wave.open(str(self.audio_path), "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(8000)
            audio.writeframes(b"\0\0" * 8000)
        self.decode_returncode = 1
        with self.assertRaises(SceneSynchronizationError):
            synchronize_scene(self.scene, self.audio_info, self.video_relative, self.subtitle_relative)

    def test_corrupt_probe_metadata_and_multistream_scene_video_are_rejected(self):
        self.probe_returncode = 1
        with self.assertRaises(SceneSynchronizationError):
            synchronize_scene(self.scene, self.audio_info, self.video_relative, self.subtitle_relative)
        self.probe_returncode = 0
        original = self._run

        def two_video_streams(command, **kwargs):
            result = original(command, **kwargs)
            if command[0] == "ffprobe-test" and Path(command[-1]).suffix == ".mp4":
                payload = json.loads(result.stdout)
                payload["streams"].append({"codec_type": "audio"})
                result.stdout = json.dumps(payload)
            return result

        with patch("backend.video.synchronizer.subprocess.run", side_effect=two_video_streams):
            with self.assertRaises(SceneSynchronizationError):
                synchronize_scene(self.scene, self.audio_info, self.video_relative, self.subtitle_relative)

    def test_invalid_srt_order_timestamp_or_audio_bound_is_rejected(self):
        self.subtitle_path.write_text(
            "1\n00:00:00,500 --> 00:00:01,100\nlate cue\n", encoding="utf-8",
        )
        with self.assertRaises(SceneSynchronizationError):
            synchronize_scene(self.scene, self.audio_info, self.video_relative, self.subtitle_relative)
        self.subtitle_path.write_text("1\nnot a timestamp\ntext\n", encoding="utf-8")
        with self.assertRaises(SceneSynchronizationError):
            synchronize_scene(self.scene, self.audio_info, self.video_relative, self.subtitle_relative)

    def test_invalid_scene_or_audio_metadata_is_rejected(self):
        scene = dict(self.scene, scene_id="SCN000111")
        with self.assertRaises(SceneSynchronizationError):
            synchronize_scene(scene, self.audio_info, self.video_relative, self.subtitle_relative)
        with self.assertRaises(SceneSynchronizationError):
            synchronize_scene(self.scene, {"audio_path": self.audio_relative}, self.video_relative,
                              self.subtitle_relative)


if __name__ == "__main__":
    unittest.main()
