"""Verify an existing scene's video, narration audio, and subtitle pairing."""
from __future__ import annotations

import json
import math
import re
import subprocess
import wave
from fractions import Fraction
from pathlib import Path
from typing import Any

from backend.config.settings import get_settings
from backend.utils.files import project_relative_path, resolve_project_path
from backend.video.subtitle_generator import SubtitleGenerationError, parse_srt


AUDIO_METADATA_TOLERANCE_SECONDS = 0.05
_SCENE_FIELDS = {
    "scene_id", "sequence_number", "purpose", "narration", "visuals",
    "target_duration", "transitions", "emphasis", "actual_duration", "status",
}
_SCENE_ID = re.compile(r"^SCN_[0-9]{6}$")


class SceneSynchronizationError(RuntimeError):
    """A scene's persisted media pairing failed synchronization checks."""


def _positive_duration(value: Any, message: str) -> float:
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(float(value)) or float(value) <= 0):
        raise SceneSynchronizationError(message)
    return float(value)


def _resolve_generated_path(value: Any, description: str) -> tuple[Path, str]:
    if not isinstance(value, str) or not value.strip() or Path(value).is_absolute():
        raise SceneSynchronizationError(f"{description} path is invalid.")
    try:
        path = resolve_project_path(value)
        generated_root = get_settings().generated_root.resolve()
        path.relative_to(generated_root)
        relative = project_relative_path(path)
    except (TypeError, ValueError, OSError) as exc:
        raise SceneSynchronizationError(f"{description} path is outside generated media.") from exc
    if not path.is_file() or path.stat().st_size <= 0:
        raise SceneSynchronizationError(f"{description} file is missing or empty.")
    return path, relative


def _run_probe(path: Path, ffprobe_path: str, entries: str) -> dict[str, Any]:
    try:
        result = subprocess.run(
            [ffprobe_path, "-v", "error", "-show_entries", entries,
             "-of", "json", str(path)],
            capture_output=True, text=True, timeout=30, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise SceneSynchronizationError("Media metadata probing is unavailable.") from exc
    if result.returncode != 0:
        raise SceneSynchronizationError("Media metadata probe rejected an input.")
    try:
        payload = json.loads(result.stdout)
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise SceneSynchronizationError("Media metadata is malformed.") from exc
    if not isinstance(payload, dict):
        raise SceneSynchronizationError("Media metadata is malformed.")
    return payload


def _decode(path: Path, ffmpeg_path: str) -> None:
    try:
        result = subprocess.run(
            [ffmpeg_path, "-v", "error", "-xerror", "-i", str(path), "-f", "null", "-"],
            capture_output=True, text=True, timeout=120, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise SceneSynchronizationError("Media decode validation is unavailable.") from exc
    if result.returncode != 0:
        raise SceneSynchronizationError("A media input could not be fully decoded.")


def _probe_audio(path: Path, ffprobe_path: str, ffmpeg_path: str) -> float:
    try:
        with wave.open(str(path), "rb") as wav:
            if (wav.getnframes() <= 0 or wav.getframerate() <= 0
                    or wav.getnchannels() <= 0):
                raise SceneSynchronizationError("Narration WAV metadata is invalid.")
    except (wave.Error, EOFError, OSError) as exc:
        raise SceneSynchronizationError("Narration audio is not a readable WAV.") from exc
    payload = _run_probe(path, ffprobe_path, "format=duration:stream=codec_type")
    try:
        streams = payload["streams"]
        duration = _positive_duration(float(payload["format"]["duration"]),
                                      "Narration duration is invalid.")
        if (not isinstance(streams, list) or len(streams) != 1
                or streams[0].get("codec_type") != "audio"):
            raise SceneSynchronizationError("Narration must contain exactly one audio stream.")
    except (KeyError, TypeError, ValueError) as exc:
        if isinstance(exc, SceneSynchronizationError):
            raise
        raise SceneSynchronizationError("Narration media metadata is invalid.") from exc
    _decode(path, ffmpeg_path)
    return duration


def _probe_video(path: Path, ffprobe_path: str, ffmpeg_path: str) -> tuple[float, float]:
    payload = _run_probe(
        path, ffprobe_path,
        "format=duration:stream=codec_type,avg_frame_rate",
    )
    try:
        streams = payload["streams"]
        duration = _positive_duration(float(payload["format"]["duration"]),
                                      "Scene-video duration is invalid.")
        videos = [stream for stream in streams if stream.get("codec_type") == "video"]
        audios = [stream for stream in streams if stream.get("codec_type") == "audio"]
        frame_rate = Fraction(videos[0]["avg_frame_rate"])
        frame_duration = float(1 / frame_rate)
    except (KeyError, TypeError, ValueError, ZeroDivisionError, IndexError) as exc:
        raise SceneSynchronizationError("Scene-video media metadata is invalid.") from exc
    if (not isinstance(streams, list) or len(videos) != 1 or audios
            or frame_rate <= 0 or not math.isfinite(frame_duration)
            or frame_duration <= 0):
        raise SceneSynchronizationError("Scene video must contain one valid silent video stream.")
    _decode(path, ffmpeg_path)
    return duration, frame_duration


def synchronize_scene(
    scene: dict,
    audio_info: dict,
    video_path: str,
    subtitle_path: str,
) -> dict:
    """Verify an existing asset pairing and return its project-relative paths.

    No media is generated, modified, muxed, retimed, or deleted here. Database
    ownership is verified by the orchestration stage before this function runs.
    """
    if not isinstance(scene, dict) or set(scene) != _SCENE_FIELDS:
        raise SceneSynchronizationError("Persisted scene structure is invalid.")
    if (not isinstance(scene.get("scene_id"), str)
            or _SCENE_ID.fullmatch(scene["scene_id"]) is None
            or isinstance(scene.get("sequence_number"), bool)
            or not isinstance(scene.get("sequence_number"), int)
            or scene["sequence_number"] < 1
            or scene.get("status") not in {"RENDERED", "SYNCHRONIZED"}):
        raise SceneSynchronizationError("Scene identity or synchronization state is invalid.")
    persisted_duration = _positive_duration(
        scene.get("actual_duration"), "Persisted scene audio duration is invalid."
    )
    if not isinstance(audio_info, dict) or set(audio_info) != {"audio_path", "measured_duration"}:
        raise SceneSynchronizationError("Audio synchronization metadata is invalid.")
    supplied_duration = _positive_duration(
        audio_info.get("measured_duration"), "Measured audio duration is invalid."
    )

    audio, audio_relative = _resolve_generated_path(audio_info.get("audio_path"), "Narration audio")
    video, video_relative = _resolve_generated_path(video_path, "Scene video")
    subtitle, subtitle_relative = _resolve_generated_path(subtitle_path, "Scene subtitles")
    settings = get_settings()

    audio_duration = _probe_audio(audio, settings.ffprobe_path, settings.ffmpeg_path)
    if (abs(audio_duration - supplied_duration) > AUDIO_METADATA_TOLERANCE_SECONDS
            or abs(audio_duration - persisted_duration) > AUDIO_METADATA_TOLERANCE_SECONDS):
        raise SceneSynchronizationError("Fresh and persisted narration durations disagree.")

    video_duration, frame_duration = _probe_video(
        video, settings.ffprobe_path, settings.ffmpeg_path,
    )
    frame_tolerance = frame_duration + 0.001
    if abs(video_duration - audio_duration) > frame_tolerance:
        raise SceneSynchronizationError("Scene-video duration does not match narration duration.")

    try:
        subtitle_text = subtitle.read_text(encoding="utf-8")
        cues = parse_srt(subtitle_text, audio_duration)
    except (OSError, UnicodeError, SubtitleGenerationError) as exc:
        raise SceneSynchronizationError("Scene subtitles failed structural validation.") from exc
    if any(float(cue["end_ms"]) / 1000 > video_duration + frame_tolerance
           for cue in cues):
        raise SceneSynchronizationError("A subtitle cue extends beyond the scene-video timeline.")

    return {
        "scene_id": scene["scene_id"],
        "video_path": video_relative,
        "audio_path": audio_relative,
        "subtitle_path": subtitle_relative,
        "actual_duration": audio_duration,
        "synchronized": True,
    }
