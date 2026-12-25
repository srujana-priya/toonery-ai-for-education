"""TTS contract tests with a fake SAPI engine; no speech is emitted."""
from __future__ import annotations

import json
import tempfile
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from backend.video.tts_engine import AudioGenerationError, generate_audio, probe_audio_duration


class _FakeSapiEngine:
    def save_to_file(self, text: str, path: str) -> None:
        with wave.open(path, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(8000)
            wav.writeframes(b"\0\0" * 8000)

    def runAndWait(self) -> None:
        pass

    def stop(self) -> None:
        pass


class TtsEngineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.root = Path(self.temp.name)
        self.settings = SimpleNamespace(project_root=self.root, ffprobe_path="ffprobe")
        self.settings_patch = patch("backend.video.tts_engine.get_settings", return_value=self.settings)
        self.settings_patch.start()
        self.files_settings_patch = patch("backend.utils.files.get_settings", return_value=self.settings)
        self.files_settings_patch.start()

    def tearDown(self):
        self.files_settings_patch.stop()
        self.settings_patch.stop()
        self.temp.cleanup()

    def test_probe_requires_readable_nonempty_wav_and_valid_media_metadata(self):
        wav_path = self.root / "probe.wav"
        _FakeSapiEngine().save_to_file("hello", str(wav_path))
        with patch("backend.video.tts_engine.subprocess.run", return_value=SimpleNamespace(
            returncode=0, stdout=json.dumps({
                "streams": [{"codec_type": "audio"}], "format": {"duration": "1.0"},
            }),
        )) as probe:
            self.assertEqual(probe_audio_duration(wav_path), 1.0)
            self.assertEqual(probe.call_args.kwargs["timeout"], 30)

        with self.assertRaises(AudioGenerationError):
            probe_audio_duration(self.root / "missing.wav")
        bad = self.root / "bad.wav"
        bad.write_text("not wave", encoding="utf-8")
        with self.assertRaises(AudioGenerationError):
            probe_audio_duration(bad)

    @unittest.skipUnless(__import__("os").name == "nt", "Windows SAPI contract")
    def test_generation_uses_sapi_measures_output_and_never_overwrites(self):
        fake_module = SimpleNamespace(init=lambda driverName: _FakeSapiEngine())
        destination = self.root / "generated" / "scene.wav"
        with patch.dict("sys.modules", {"pyttsx3": fake_module}), \
             patch("backend.video.tts_engine.probe_audio_duration", return_value=1.25) as probe:
            result = generate_audio("SCN_000001", "Display narration", str(destination))
        probe.assert_called_once()
        self.assertEqual(result, {
            "audio_path": "generated/scene.wav", "actual_duration": 1.25,
        })
        self.assertTrue(destination.is_file())
        self.assertEqual(list(destination.parent.glob("*.tmp.wav")), [])
        with patch.dict("sys.modules", {"pyttsx3": fake_module}):
            with self.assertRaisesRegex(AudioGenerationError, "already exists"):
                generate_audio("SCN_000001", "Text", str(destination))

    def test_invalid_narration_fails_before_provider_load(self):
        with patch.dict("sys.modules", {"pyttsx3": None}):
            with self.assertRaises(AudioGenerationError):
                generate_audio("SCN_000001", "   ", "generated/audio.wav")


if __name__ == "__main__":
    unittest.main()
