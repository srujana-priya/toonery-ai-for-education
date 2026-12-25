"""Mocked tests for safe FFmpeg command construction and output gating."""
from __future__ import annotations

import subprocess
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from backend.utils.files import project_relative_path, resolve_project_path
from backend.video.ffmpeg_assembler import (
    VideoAssemblyError,
    _encoder_options,
    _filter_graph,
    _probe_final_output,
    assemble_video,
)


class FFmpegAssemblerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix=".wh-assembler-test-", dir=Path.cwd())
        self.addCleanup(self.temp.cleanup)
        self.project_root = Path(self.temp.name) / "project"
        self.generated_root = self.project_root / "generated"
        self.generated_root.mkdir(parents=True)
        self.settings = SimpleNamespace(
            project_root=self.project_root, generated_root=self.generated_root,
            ffmpeg_path="ffmpeg-test", ffprobe_path="ffprobe-test",
        )
        for target in (
            "backend.video.ffmpeg_assembler.get_settings",
            "backend.video.synchronizer.get_settings",
            "backend.utils.files.get_settings",
        ):
            item = patch(target, return_value=self.settings)
            item.start()
            self.addCleanup(item.stop)
        self.scene_inputs = []
        for index in range(1, 3):
            scene_dir = self.generated_root / f"scene_{index:06d}"
            scene_dir.mkdir()
            paths = [scene_dir / f"{kind}_{index}.dat" for kind in ("video", "audio", "subtitle")]
            for path in paths:
                path.write_bytes(b"fixture")
            paths[2].write_text(
                f"1\n00:00:00,000 --> 00:00:00,800\nCue {index}\n", encoding="utf-8",
            )
            self.scene_inputs.append({
                "scene_id": f"SCN_00000{index}",
                "video_path": project_relative_path(paths[0]),
                "audio_path": project_relative_path(paths[1]),
                "subtitle_path": project_relative_path(paths[2]),
                "actual_duration": 1.0,
                "synchronized": True,
            })
        self.output = self.generated_root / "staging" / "final_video.mp4"

    def _patch_media_checks(self):
        return (
            patch("backend.video.ffmpeg_assembler._probe_audio", return_value=1.0),
            patch("backend.video.ffmpeg_assembler._probe_video", return_value=(1.0, 1 / 30)),
            patch("backend.video.ffmpeg_assembler._encoder_options", return_value=[
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            ]),
            patch("backend.video.ffmpeg_assembler._probe_final_output"),
        )

    def test_builds_ordered_profile_and_burns_each_srt(self):
        captured = {}

        def run(args, **kwargs):
            captured["args"] = args
            captured["cwd"] = kwargs["cwd"]
            captured["graph"] = args[args.index("-filter_complex") + 1]
            self.output.parent.mkdir(parents=True, exist_ok=True)
            self.output.write_bytes(b"verified-output")
            return subprocess.CompletedProcess(args, 0, "", "")

        patches = self._patch_media_checks()
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        with patch("backend.video.ffmpeg_assembler.subprocess.run", side_effect=run):
            result = assemble_video(self.scene_inputs, str(self.output))

        self.assertEqual(result, str(self.output.resolve()))
        args = captured["args"]
        input_paths = [args[index + 1] for index, value in enumerate(args[:-1]) if value == "-i"]
        self.assertEqual(input_paths, [
            str(resolve_project_path(self.scene_inputs[0]["video_path"])),
            str(resolve_project_path(self.scene_inputs[0]["audio_path"])),
            str(resolve_project_path(self.scene_inputs[1]["video_path"])),
            str(resolve_project_path(self.scene_inputs[1]["audio_path"])),
        ])
        self.assertIn("-c:v", args)
        self.assertIn("libx264", args)
        self.assertIn("-crf", args)
        self.assertIn("23", args)
        self.assertIn("-r", args)
        self.assertIn("30", args)
        self.assertIn("-c:a", args)
        self.assertIn("aac", args)
        self.assertIn("-ar", args)
        self.assertIn("48000", args)
        self.assertIn("-ac", args)
        self.assertIn("2", args)
        self.assertIn("subtitle_000001.srt", captured["graph"])
        self.assertIn("subtitle_000002.srt", captured["graph"])
        self.assertIn("FontName=Arial", captured["graph"])
        self.assertIn("concat=n=2:v=1:a=1", captured["graph"])

    def test_missing_unrecorded_or_invalid_scene_inputs_fail_before_ffmpeg(self):
        with self.assertRaises(VideoAssemblyError):
            assemble_video([], str(self.output))
        malformed = [dict(self.scene_inputs[0])]
        malformed[0]["synchronized"] = False
        with self.assertRaises(VideoAssemblyError):
            assemble_video(malformed, str(self.output))
        malformed = [dict(self.scene_inputs[0]), dict(self.scene_inputs[0])]
        with self.assertRaises(VideoAssemblyError):
            assemble_video(malformed, str(self.output))
        resolve_project_path(self.scene_inputs[0]["subtitle_path"]).write_text("bad srt", encoding="utf-8")
        with patch("backend.video.ffmpeg_assembler._probe_audio", return_value=1.0), \
             patch("backend.video.ffmpeg_assembler._probe_video", return_value=(1.0, 1 / 30)):
            with self.assertRaises(VideoAssemblyError):
                assemble_video(self.scene_inputs[:1], str(self.output))

    def test_existing_output_is_never_overwritten(self):
        self.output.parent.mkdir(parents=True)
        self.output.write_bytes(b"preexisting")
        with self.assertRaisesRegex(VideoAssemblyError, "never overwritten"):
            assemble_video(self.scene_inputs, str(self.output))
        self.assertEqual(self.output.read_bytes(), b"preexisting")

    def test_ffmpeg_failure_timeout_and_missing_output_are_rejected(self):
        patches = self._patch_media_checks()
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        with patch("backend.video.ffmpeg_assembler.subprocess.run",
                   return_value=subprocess.CompletedProcess([], 1, "", "failure")):
            with self.assertRaisesRegex(VideoAssemblyError, "could not assemble"):
                assemble_video(self.scene_inputs[:1], str(self.output))
        with patch("backend.video.ffmpeg_assembler.subprocess.run",
                   side_effect=subprocess.TimeoutExpired("ffmpeg", 1)):
            with self.assertRaisesRegex(VideoAssemblyError, "timed out"):
                assemble_video(self.scene_inputs[:1], str(self.output))
        with patch("backend.video.ffmpeg_assembler.subprocess.run",
                   return_value=subprocess.CompletedProcess([], 0, "", "")):
            with self.assertRaisesRegex(VideoAssemblyError, "did not produce"):
                assemble_video(self.scene_inputs[:1], str(self.output))

    def test_missing_or_unreadable_media_is_rejected_before_assembly(self):
        audio = resolve_project_path(self.scene_inputs[0]["audio_path"])
        audio.unlink()
        with patch("backend.video.ffmpeg_assembler.subprocess.run") as run:
            with self.assertRaisesRegex(VideoAssemblyError, "missing or empty"):
                assemble_video(self.scene_inputs[:1], str(self.output))
        run.assert_not_called()
        audio.write_bytes(b"restored test fixture")

        with patch("backend.video.ffmpeg_assembler._probe_audio",
                   side_effect=VideoAssemblyError("bad audio")), \
             patch("backend.video.ffmpeg_assembler.subprocess.run") as run:
            with self.assertRaises(VideoAssemblyError):
                assemble_video(self.scene_inputs[:1], str(self.output))
        run.assert_not_called()

        with patch("backend.video.ffmpeg_assembler._probe_audio", return_value=1.0), \
             patch("backend.video.ffmpeg_assembler._probe_video",
                   side_effect=VideoAssemblyError("bad video")), \
             patch("backend.video.ffmpeg_assembler.subprocess.run") as run:
            with self.assertRaises(VideoAssemblyError):
                assemble_video(self.scene_inputs[:1], str(self.output))
        run.assert_not_called()

    def test_empty_or_unreadable_output_is_rejected_and_staging_output_cleaned(self):
        patches = self._patch_media_checks()
        for item in patches:
            item.start()
            self.addCleanup(item.stop)

        def empty_output(args, **kwargs):
            self.output.parent.mkdir(parents=True, exist_ok=True)
            self.output.write_bytes(b"")
            return subprocess.CompletedProcess(args, 0, "", "")

        with patch("backend.video.ffmpeg_assembler.subprocess.run", side_effect=empty_output):
            with self.assertRaisesRegex(VideoAssemblyError, "non-empty"):
                assemble_video(self.scene_inputs[:1], str(self.output))
        self.assertFalse(self.output.exists())

        def nonempty_output(args, **kwargs):
            self.output.write_bytes(b"unreadable media")
            return subprocess.CompletedProcess(args, 0, "", "")

        with patch("backend.video.ffmpeg_assembler.subprocess.run", side_effect=nonempty_output), \
             patch("backend.video.ffmpeg_assembler._probe_final_output",
                   side_effect=VideoAssemblyError("bad output")):
            with self.assertRaises(VideoAssemblyError):
                assemble_video(self.scene_inputs[:1], str(self.output))
        self.assertFalse(self.output.exists())

    def test_h264_encoder_fallback_is_only_the_documented_windows_encoder(self):
        encoders = "V..... h264_mf Windows Media Foundation H.264 Encoder\n A..... aac AAC encoder"
        filters = " ... subtitles V->V Render text subtitles onto input video"
        with patch("backend.video.ffmpeg_assembler._run_capability_check",
                   side_effect=[encoders, filters]):
            self.assertEqual(_encoder_options("ffmpeg-test"), [
                "-c:v", "h264_mf", "-b:v", "4M",
            ])

    def test_final_probe_accepts_required_profile_and_rejects_each_profile_mismatch(self):
        valid = {
            "format": {"format_name": "mov,mp4,m4a,3gp,3g2,mj2", "duration": "2.0"},
            "streams": [
                {"codec_type": "video", "codec_name": "h264", "width": 1280,
                 "height": 720, "r_frame_rate": "30/1", "avg_frame_rate": "30/1",
                 "pix_fmt": "yuv420p"},
                {"codec_type": "audio", "codec_name": "aac", "sample_rate": "48000",
                 "channels": 2, "channel_layout": "stereo"},
            ],
        }

        def run(payload):
            return [
                subprocess.CompletedProcess([], 0, json.dumps(payload), ""),
                subprocess.CompletedProcess([], 0, "", ""),
            ]

        output = self.generated_root / "final.mp4"
        output.write_bytes(b"media")
        with patch("backend.video.ffmpeg_assembler.subprocess.run", side_effect=run(valid)):
            _probe_final_output(output, self.settings, 2.0, 2)

        mutations = (
            lambda p: p["streams"].pop(0),
            lambda p: p["streams"].pop(),
            lambda p: p["streams"][0].update(codec_name="hevc"),
            lambda p: p["streams"][0].update(width=1920),
            lambda p: p["streams"][0].update(height=1080),
            lambda p: p["streams"][0].update(r_frame_rate="24/1"),
            lambda p: p["streams"][0].update(avg_frame_rate="24/1"),
            lambda p: p["streams"][0].update(pix_fmt="yuv420p10le"),
            lambda p: p["streams"][1].update(codec_name="mp3"),
            lambda p: p["streams"][1].update(sample_rate="44100"),
            lambda p: p["streams"][1].update(channels=1),
            lambda p: p["streams"][1].update(channel_layout="mono"),
            lambda p: p["format"].update(format_name="matroska,webm"),
            lambda p: p["format"].update(duration="0"),
            lambda p: p["format"].update(duration="8"),
        )
        for mutate in mutations:
            with self.subTest(mutate=mutate):
                payload = json.loads(json.dumps(valid))
                mutate(payload)
                with patch("backend.video.ffmpeg_assembler.subprocess.run", side_effect=run(payload)):
                    with self.assertRaises(VideoAssemblyError):
                        _probe_final_output(output, self.settings, 2.0, 2)

    def test_final_probe_requires_ffprobe_and_complete_decode_success(self):
        valid = {
            "format": {"format_name": "mov,mp4,m4a,3gp,3g2,mj2", "duration": "2.0"},
            "streams": [
                {"codec_type": "video", "codec_name": "h264", "width": 1280,
                 "height": 720, "r_frame_rate": "30/1", "avg_frame_rate": "30/1",
                 "pix_fmt": "yuv420p"},
                {"codec_type": "audio", "codec_name": "aac", "sample_rate": "48000",
                 "channels": 2, "channel_layout": "stereo"},
            ],
        }
        output = self.generated_root / "final.mp4"
        output.write_bytes(b"media")
        with patch("backend.video.ffmpeg_assembler.subprocess.run",
                   return_value=subprocess.CompletedProcess([], 1, "", "probe failure")):
            with self.assertRaisesRegex(VideoAssemblyError, "readable media"):
                _probe_final_output(output, self.settings, 2.0, 2)
        with patch("backend.video.ffmpeg_assembler.subprocess.run", side_effect=[
            subprocess.CompletedProcess([], 0, json.dumps(valid), ""),
            subprocess.CompletedProcess([], 1, "", "decode failure"),
        ]):
            with self.assertRaisesRegex(VideoAssemblyError, "decode check"):
                _probe_final_output(output, self.settings, 2.0, 2)


if __name__ == "__main__":
    unittest.main()
