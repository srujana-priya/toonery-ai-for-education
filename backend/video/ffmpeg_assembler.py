"""Assemble verified scene media into the final, subtitle-burned MP4."""
from __future__ import annotations

import json
import logging
import math
import re
import shutil
import subprocess
import tempfile
from fractions import Fraction
from pathlib import Path
from typing import Any

from backend.config.settings import get_settings
from backend.utils.files import resolve_project_path
from backend.video.subtitle_generator import SubtitleGenerationError, parse_srt
from backend.video.synchronizer import (
    AUDIO_METADATA_TOLERANCE_SECONDS,
    SceneSynchronizationError,
    _probe_audio,
    _probe_video,
)


LOGGER = logging.getLogger(__name__)
VIDEO_FPS = 30
VIDEO_WIDTH = 1280
VIDEO_HEIGHT = 720
VIDEO_PIXEL_FORMAT = "yuv420p"
VIDEO_CRF = 23
VIDEO_PRESET = "veryfast"
VIDEO_FALLBACK_BITRATE = "4M"
AUDIO_SAMPLE_RATE = 48000
AUDIO_BITRATE = "192k"
_SCENE_ID = re.compile(r"^SCN_[0-9]{6}$")
_INPUT_FIELDS = {
    "scene_id", "video_path", "audio_path", "subtitle_path",
    "actual_duration", "synchronized",
}
_SUBTITLE_STYLE = (
    "FontName=Arial,FontSize=24,PrimaryColour=&H00FFFFFF,"
    "OutlineColour=&H00000000,BackColour=&H80000000,BorderStyle=3,"
    "Outline=1,Shadow=0,Alignment=2,MarginV=36"
)


class VideoAssemblyError(RuntimeError):
    """Final media assembly failed safely."""


def _duration(value: Any) -> float:
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(float(value)) or float(value) <= 0):
        raise VideoAssemblyError("Scene input duration is invalid.")
    return float(value)


def _resolve_media(value: Any, label: str) -> tuple[Path, str]:
    if not isinstance(value, str) or not value.strip() or Path(value).is_absolute():
        raise VideoAssemblyError(f"{label} path is invalid.")
    try:
        path = resolve_project_path(value)
        path.relative_to(get_settings().generated_root.resolve())
        if not path.is_file() or path.stat().st_size <= 0:
            raise VideoAssemblyError(f"{label} file is missing or empty.")
    except VideoAssemblyError:
        raise
    except (OSError, TypeError, ValueError) as exc:
        raise VideoAssemblyError(f"{label} path is outside generated media.") from exc
    return path, value


def _validated_inputs(scene_inputs: list[dict]) -> tuple[list[dict], float]:
    if not isinstance(scene_inputs, list) or not scene_inputs:
        raise VideoAssemblyError("At least one synchronized scene is required.")
    normalized: list[dict] = []
    seen: set[str] = set()
    total = 0.0
    settings = get_settings()
    for scene_input in scene_inputs:
        if not isinstance(scene_input, dict) or set(scene_input) != _INPUT_FIELDS:
            raise VideoAssemblyError("Synchronized scene input structure is invalid.")
        scene_id = scene_input.get("scene_id")
        if (not isinstance(scene_id, str) or _SCENE_ID.fullmatch(scene_id) is None
                or scene_id in seen or scene_input.get("synchronized") is not True):
            raise VideoAssemblyError("Synchronized scene identity or state is invalid.")
        seen.add(scene_id)
        expected_audio_duration = _duration(scene_input.get("actual_duration"))
        video, video_relative = _resolve_media(scene_input.get("video_path"), "Scene video")
        audio, audio_relative = _resolve_media(scene_input.get("audio_path"), "Scene audio")
        subtitle, subtitle_relative = _resolve_media(scene_input.get("subtitle_path"), "Scene subtitles")
        try:
            audio_duration = _probe_audio(audio, settings.ffprobe_path, settings.ffmpeg_path)
            if abs(audio_duration - expected_audio_duration) > AUDIO_METADATA_TOLERANCE_SECONDS:
                raise VideoAssemblyError("Scene audio duration disagrees with synchronization metadata.")
            video_duration, frame_duration = _probe_video(
                video, settings.ffprobe_path, settings.ffmpeg_path,
            )
            if abs(video_duration - audio_duration) > frame_duration + 0.001:
                raise VideoAssemblyError("Scene video duration disagrees with its narration audio.")
            cues = parse_srt(subtitle.read_text(encoding="utf-8"), audio_duration)
            if any(float(cue["end_ms"]) / 1000 > video_duration + frame_duration + 0.001
                   for cue in cues):
                raise VideoAssemblyError("A subtitle cue exceeds the verified scene timeline.")
        except VideoAssemblyError:
            raise
        except (OSError, UnicodeError, SubtitleGenerationError, SceneSynchronizationError) as exc:
            raise VideoAssemblyError("A synchronized scene input failed fresh media validation.") from exc
        total += audio_duration
        if not math.isfinite(total):
            raise VideoAssemblyError("Combined narration duration is invalid.")
        normalized.append({
            "scene_id": scene_id,
            "video": video,
            "audio": audio,
            "subtitle": subtitle,
            "audio_duration": audio_duration,
            "video_duration": video_duration,
        })
    return normalized, total


def _run_capability_check(ffmpeg_path: str, option: str) -> str:
    try:
        result = subprocess.run(
            [ffmpeg_path, "-hide_banner", option], capture_output=True, text=True,
            timeout=20, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise VideoAssemblyError("The configured FFmpeg executable is unavailable.") from exc
    if result.returncode != 0:
        raise VideoAssemblyError("FFmpeg capability inspection failed.")
    return (result.stdout or "") + "\n" + (result.stderr or "")


def _encoder_options(ffmpeg_path: str) -> list[str]:
    encoders = _run_capability_check(ffmpeg_path, "-encoders")
    filters = _run_capability_check(ffmpeg_path, "-filters")
    if not re.search(r"\baac\b", encoders):
        raise VideoAssemblyError("Configured FFmpeg does not provide the required AAC encoder.")
    if not re.search(r"\bsubtitles\b", filters):
        raise VideoAssemblyError("Configured FFmpeg lacks the required subtitle filter.")
    if re.search(r"\blibx264\b", encoders):
        return ["-c:v", "libx264", "-preset", VIDEO_PRESET, "-crf", str(VIDEO_CRF)]
    if re.search(r"\bh264_mf\b", encoders):
        return ["-c:v", "h264_mf", "-b:v", VIDEO_FALLBACK_BITRATE]
    raise VideoAssemblyError("Configured FFmpeg has no approved H.264 encoder.")


def _filter_graph(scene_inputs: list[dict]) -> str:
    parts: list[str] = []
    concat_inputs: list[str] = []
    for index, item in enumerate(scene_inputs):
        duration = f"{item['audio_duration']:.9f}"
        subtitle_name = f"subtitle_{index + 1:06d}.srt"
        video_label = f"v{index}"
        audio_label = f"a{index}"
        parts.append(
            f"[{2 * index}:v:0]fps=fps={VIDEO_FPS}:round=near,"
            f"scale={VIDEO_WIDTH}:{VIDEO_HEIGHT}:force_original_aspect_ratio=decrease,"
            f"pad={VIDEO_WIDTH}:{VIDEO_HEIGHT}:(ow-iw)/2:(oh-ih)/2:color=black,"
            f"setsar=1,format={VIDEO_PIXEL_FORMAT},"
            f"tpad=stop_mode=clone:stop_duration={duration},trim=duration={duration},"
            f"setpts=PTS-STARTPTS,subtitles=filename={subtitle_name}:"
            f"force_style='{_SUBTITLE_STYLE}',format={VIDEO_PIXEL_FORMAT}[{video_label}]"
        )
        parts.append(
            f"[{2 * index + 1}:a:0]aresample={AUDIO_SAMPLE_RATE},"
            "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"apad=whole_dur={duration},atrim=duration={duration},"
            f"asetpts=PTS-STARTPTS[{audio_label}]"
        )
        concat_inputs.extend((f"[{video_label}]", f"[{audio_label}]"))
    parts.append(
        f"{''.join(concat_inputs)}concat=n={len(scene_inputs)}:v=1:a=1[outv][outa]"
    )
    return ";\n".join(parts) + "\n"


def _probe_final_output(path: Path, settings, expected_duration: float, scene_count: int) -> None:
    try:
        result = subprocess.run(
            [settings.ffprobe_path, "-v", "error", "-show_entries",
             "format=format_name,duration:stream=codec_type,codec_name,width,height,r_frame_rate,avg_frame_rate,pix_fmt,sample_rate,channels,channel_layout",
             "-of", "json", str(path)],
            capture_output=True, text=True, timeout=30, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise VideoAssemblyError("Final MP4 media probing is unavailable.") from exc
    if result.returncode != 0:
        raise VideoAssemblyError("FFmpeg output is not a readable media file.")
    try:
        payload = json.loads(result.stdout)
        streams = payload["streams"]
        video = [s for s in streams if s.get("codec_type") == "video"]
        audio = [s for s in streams if s.get("codec_type") == "audio"]
        format_names = payload["format"]["format_name"].split(",")
        media_duration = float(payload["format"]["duration"])
        frame_rate = Fraction(video[0]["r_frame_rate"])
        average_frame_rate = Fraction(video[0]["avg_frame_rate"])
        valid = (
            "mp4" in format_names
            and len(video) == 1 and len(audio) == 1
            and video[0].get("codec_name") == "h264"
            and video[0].get("width") == VIDEO_WIDTH
            and video[0].get("height") == VIDEO_HEIGHT
            and video[0].get("pix_fmt") == VIDEO_PIXEL_FORMAT
            and frame_rate == VIDEO_FPS and average_frame_rate == VIDEO_FPS
            and audio[0].get("codec_name") == "aac"
            and int(audio[0].get("sample_rate")) == AUDIO_SAMPLE_RATE
            and int(audio[0].get("channels")) == 2
            and audio[0].get("channel_layout") == "stereo"
            and math.isfinite(media_duration) and media_duration > 0
        )
    except (KeyError, TypeError, ValueError, ZeroDivisionError, IndexError):
        valid = False
        media_duration = 0.0
    # Video frame quantization can add less than one output frame per scene;
    # AAC packetization can add less than one AAC frame to the complete timeline.
    duration_tolerance = scene_count / VIDEO_FPS + 1024 / AUDIO_SAMPLE_RATE
    if (not valid or abs(media_duration - expected_duration) > duration_tolerance):
        raise VideoAssemblyError("Assembled MP4 does not match the required media profile or timeline.")
    try:
        decoded = subprocess.run(
            [settings.ffmpeg_path, "-v", "error", "-xerror", "-i", str(path),
             "-f", "null", "-"],
            capture_output=True, text=True, timeout=180, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise VideoAssemblyError("Final MP4 decode validation is unavailable.") from exc
    if decoded.returncode != 0:
        raise VideoAssemblyError("Assembled MP4 failed a complete decode check.")


def assemble_video(scene_inputs: list[dict], output_path: str) -> str:
    """Assemble verified, ordered scene pairings into an MP4.

    Database ownership and scene order are checked by the orchestration stage;
    this module rechecks the media and timeline before passing them to FFmpeg.
    Existing output paths are never overwritten.
    """
    settings = get_settings()
    if not isinstance(output_path, str) or not output_path.strip():
        raise VideoAssemblyError("Assembly output path is invalid.")
    target = Path(output_path).resolve()
    try:
        target.relative_to(settings.generated_root.resolve())
    except ValueError as exc:
        raise VideoAssemblyError("Assembly output must be inside generated media.") from exc
    if target.suffix.lower() != ".mp4":
        raise VideoAssemblyError("Assembly output must use the MP4 extension.")
    if target.exists():
        raise VideoAssemblyError("An existing assembly output is never overwritten.")
    inputs, expected_duration = _validated_inputs(scene_inputs)
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        staging_dir = Path(tempfile.mkdtemp(prefix=".wh-assembly-input-", dir=target.parent))
    except OSError as exc:
        raise VideoAssemblyError("Assembly staging could not be created.") from exc
    output_created = False
    try:
        for index, item in enumerate(inputs, start=1):
            shutil.copyfile(item["subtitle"], staging_dir / f"subtitle_{index:06d}.srt")
        filter_graph = _filter_graph(inputs)
        video_encoder = _encoder_options(settings.ffmpeg_path)
        command = [settings.ffmpeg_path, "-hide_banner", "-nostdin", "-loglevel", "error", "-n"]
        for item in inputs:
            command.extend(("-i", str(item["video"]), "-i", str(item["audio"])))
        command.extend((
            "-filter_complex", filter_graph,
            "-map", "[outv]", "-map", "[outa]",
            *video_encoder,
            "-profile:v", "high", "-pix_fmt", VIDEO_PIXEL_FORMAT,
            "-r", str(VIDEO_FPS), "-c:a", "aac", "-b:a", AUDIO_BITRATE,
            "-ar", str(AUDIO_SAMPLE_RATE), "-ac", "2", "-movflags", "+faststart",
            "-f", "mp4", str(target),
        ))
        # The target was confirmed absent above; from this point a partial file
        # can only be this invocation's unverified staging output.
        output_created = True
        try:
            completed = subprocess.run(
                command, cwd=staging_dir, capture_output=True, text=True,
                timeout=max(180, int(expected_duration * 8)), check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise VideoAssemblyError("FFmpeg assembly timed out.") from exc
        except OSError as exc:
            raise VideoAssemblyError("The configured FFmpeg executable could not be started.") from exc
        if completed.returncode != 0:
            raise VideoAssemblyError("FFmpeg could not assemble the synchronized scenes.")
        if not target.is_file() or target.stat().st_size <= 0:
            raise VideoAssemblyError("FFmpeg did not produce a non-empty output file.")
        output_created = True
        _probe_final_output(target, settings, expected_duration, len(inputs))
    except Exception as exc:
        if output_created:
            # This path is only the caller-owned staging target, never a published asset.
            try:
                target.unlink(missing_ok=True)
            except OSError as cleanup_error:
                LOGGER.error("Invalid staged assembly cleanup failed (error_type=%s).",
                             type(cleanup_error).__name__)
        try:
            shutil.rmtree(staging_dir)
        except OSError as cleanup_error:
            LOGGER.error("Assembly input cleanup failed (error_type=%s, stage=%s).",
                         type(cleanup_error).__name__, staging_dir.name)
        if isinstance(exc, VideoAssemblyError):
            raise
        raise VideoAssemblyError("Final video assembly failed safely.") from exc
    try:
        shutil.rmtree(staging_dir)
    except OSError as cleanup_error:
        LOGGER.error("Assembly input cleanup failed after output verification (error_type=%s, stage=%s).",
                     type(cleanup_error).__name__, staging_dir.name)
    return str(target)


def verify_assembled_video(output_path: str, scene_inputs: list[dict]) -> str:
    """Revalidate an already recorded final output without modifying it."""
    settings = get_settings()
    inputs, expected_duration = _validated_inputs(scene_inputs)
    if not isinstance(output_path, str) or not output_path.strip():
        raise VideoAssemblyError("Recorded final-video path is invalid.")
    target = Path(output_path).resolve()
    try:
        target.relative_to(settings.generated_root.resolve())
    except ValueError as exc:
        raise VideoAssemblyError("Recorded final video is outside generated media.") from exc
    if target.suffix.lower() != ".mp4" or not target.is_file() or target.stat().st_size <= 0:
        raise VideoAssemblyError("Recorded final video is missing or empty.")
    _probe_final_output(target, settings, expected_duration, len(inputs))
    return str(target)
