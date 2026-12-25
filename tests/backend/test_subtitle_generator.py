"""Unit tests for deterministic SRT formatting and safe file publication."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from backend.utils.files import get_scene_file_path, project_relative_path
from backend.video.subtitle_generator import (
    SubtitleGenerationError,
    build_srt,
    generate_subtitles,
    parse_srt,
)


class SubtitleGeneratorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="wh-subtitle-generator-", dir=Path.cwd())
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.generated = self.root / "generated"
        self.generated.mkdir()
        self.settings = SimpleNamespace(project_root=self.root, generated_root=self.generated)
        self.settings_patch = patch("backend.video.subtitle_generator.get_settings",
                                     return_value=self.settings)
        self.settings_patch.start()
        self.addCleanup(self.settings_patch.stop)
        self.files_settings_patch = patch("backend.utils.files.get_settings",
                                          return_value=self.settings)
        self.files_settings_patch.start()
        self.addCleanup(self.files_settings_patch.stop)

    def test_srt_is_ordered_and_uses_millisecond_timestamps_within_duration(self):
        content = build_srt(
            "Binary search reduces the search space substantially. "
            "It does this by examining the middle element.", 2.345,
        )
        cues = parse_srt(content, 2.345)
        self.assertEqual([cue["index"] for cue in cues], [1, 2])
        self.assertEqual(cues[0]["start_ms"], 0)
        self.assertEqual(cues[-1]["end_ms"], 2345)
        self.assertLessEqual(cues[0]["end_ms"], cues[1]["start_ms"])
        self.assertIn("00:00:00,000 -->", content)

    def test_empty_narration_and_sub_millisecond_audio_fail_safely(self):
        with self.assertRaises(SubtitleGenerationError):
            build_srt("  \n\t ", 1.0)
        with self.assertRaises(SubtitleGenerationError):
            build_srt("Hello.", 0.0009)
        with self.assertRaises(SubtitleGenerationError):
            build_srt("x" * 100, 0.001)

    def test_very_short_audio_gets_a_positive_in_bounds_cue(self):
        content = build_srt("Hi.", 0.005)
        cue, = parse_srt(content, 0.005)
        self.assertEqual((cue["start_ms"], cue["end_ms"]), (0, 5))

    def test_long_narration_splits_at_words_and_punctuation(self):
        narration = (
            "A stack follows last in, first out. "
            + "The next operation removes the newest item from the structure. " * 8
        )
        content = build_srt(narration, 24.0)
        cues = parse_srt(content, 24.0)
        self.assertGreater(len(cues), 2)
        self.assertTrue(all(len(str(cue["text"]).replace("\n", " ")) <= 84 for cue in cues))
        self.assertEqual(
            " ".join(str(cue["text"]).replace("\n", " ") for cue in cues).split(),
            narration.split(),
        )

    def test_invalid_srt_order_bounds_and_empty_cue_text_are_rejected(self):
        invalid_samples = [
            "1\n00:00:00,500 --> 00:00:00,400\nText\n",
            "1\n00:00:00,000 --> 00:00:02,000\nText\n",
            "1\n00:00:00,000 --> 00:00:00,500\n \n",
            "2\n00:00:00,000 --> 00:00:00,500\nText\n",
        ]
        for sample in invalid_samples:
            with self.subTest(sample=sample), self.assertRaises(SubtitleGenerationError):
                parse_srt(sample, 1.0)

    def test_generate_subtitles_writes_canonical_project_relative_srt(self):
        path = get_scene_file_path("STU_000001", "LES_000001", 1, "srt")
        relative = project_relative_path(path)
        result = generate_subtitles("SCN_000001", "A stack stores items.", 1.25, relative)
        self.assertEqual(result, relative)
        self.assertTrue(path.is_file())
        self.assertEqual(len(parse_srt(path.read_text(encoding="utf-8"), 1.25)), 1)

    def test_existing_output_is_never_overwritten_and_noncanonical_path_rejected(self):
        path = get_scene_file_path("STU_000001", "LES_000001", 1, "srt")
        path.parent.mkdir(parents=True)
        path.write_text("keep me", encoding="utf-8")
        with self.assertRaises(SubtitleGenerationError):
            generate_subtitles("SCN_000001", "New words.", 1.0, project_relative_path(path))
        self.assertEqual(path.read_text(encoding="utf-8"), "keep me")
        with self.assertRaises(SubtitleGenerationError):
            generate_subtitles("SCN_000001", "Text.", 1.0,
                               str(self.root / "outside.srt"))


if __name__ == "__main__":
    unittest.main()
