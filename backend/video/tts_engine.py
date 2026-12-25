"""Windows SAPI narration generation with measured WAV validation."""
from __future__ import annotations

import json
import logging
import math
import os
import subprocess
import uuid
import wave
from pathlib import Path

from backend.config.settings import get_settings
from backend.utils.files import project_relative_path, resolve_project_path


class AudioGenerationError(RuntimeError):
    """Safe failure to create or validate narration audio."""


_LOGGER = logging.getLogger(__name__)


def probe_audio_duration(path: str | Path, ffprobe_path: str | None = None) -> float:
    """Return the finite, positive decoded-container duration for a WAV file."""
    audio_path = Path(path)
    if not audio_path.is_file() or audio_path.stat().st_size <= 0:
        raise AudioGenerationError("Generated audio is missing or empty.")
    try:
        with wave.open(str(audio_path), "rb") as wav:
            if wav.getnframes() <= 0 or wav.getframerate() <= 0 or wav.getnchannels() <= 0:
                raise AudioGenerationError("Generated audio has invalid WAV metadata.")
    except (wave.Error, EOFError, OSError) as exc:
        raise AudioGenerationError("Generated audio is not a readable WAV file.") from exc

    command = [
        ffprobe_path or get_settings().ffprobe_path,
        "-v", "error", "-select_streams", "a:0",
        "-show_entries", "stream=codec_type:format=duration",
        "-of", "json", str(audio_path),
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        raise AudioGenerationError("Audio metadata probe is unavailable.") from exc
    if result.returncode != 0:
        raise AudioGenerationError("Audio metadata probe rejected the WAV file.")
    try:
        payload = json.loads(result.stdout)
        streams = payload["streams"]
        duration = float(payload["format"]["duration"])
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise AudioGenerationError("Audio metadata is invalid.") from exc
    if (len(streams) != 1 or streams[0].get("codec_type") != "audio"
            or not math.isfinite(duration) or duration <= 0):
        raise AudioGenerationError("Audio stream or duration is invalid.")
    return duration


def generate_audio(scene_id: str, narration: str, output_path: str) -> dict:
    """Generate a project-relative WAV with Windows SAPI and verify its contents.

    The final destination is never overwritten. A same-directory temporary WAV
    is verified before it is atomically published at the requested path.
    """
    if not isinstance(scene_id, str) or not scene_id.strip():
        raise AudioGenerationError("A scene ID is required for TTS.")
    if not isinstance(narration, str) or not narration.strip():
        raise AudioGenerationError("Narration must be non-empty text.")
    if not isinstance(output_path, str) or not output_path.strip():
        raise AudioGenerationError("A WAV output path is required.")
    try:
        target = (resolve_project_path(output_path) if not Path(output_path).is_absolute()
                  else Path(output_path).resolve())
        relative_path = project_relative_path(target)
    except (TypeError, ValueError, OSError) as exc:
        raise AudioGenerationError("Audio output path must be inside the WH project.") from exc
    if target.suffix.lower() != ".wav":
        raise AudioGenerationError("TTS output must use the WAV format.")
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        raise AudioGenerationError("Audio output already exists and will not be overwritten.")
    if os.name != "nt":
        raise AudioGenerationError("Windows SAPI TTS is available only on Windows.")

    temporary = target.with_name(f".{target.stem}.{uuid.uuid4().hex}.tmp.wav")
    reserved = False
    try:
        try:
            import pyttsx3
        except ImportError as exc:
            raise AudioGenerationError("The pyttsx3 TTS dependency is unavailable.") from exc
        try:
            engine = pyttsx3.init(driverName="sapi5")
            engine.save_to_file(narration, str(temporary))
            engine.runAndWait()
            engine.stop()
        except Exception as exc:
            raise AudioGenerationError("Windows SAPI could not generate narration audio.") from exc

        duration = probe_audio_duration(temporary)
        # Reserve the destination exclusively, so concurrent calls cannot
        # overwrite another plan's output. Replace only our own empty marker.
        try:
            with target.open("xb"):
                reserved = True
        except FileExistsError as exc:
            raise AudioGenerationError("Audio output already exists and will not be overwritten.") from exc
        os.replace(temporary, target)
        reserved = False
        return {"audio_path": relative_path, "actual_duration": duration}
    except AudioGenerationError:
        raise
    except OSError as exc:
        raise AudioGenerationError("Narration audio could not be safely published.") from exc
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            _LOGGER.warning("Could not remove a temporary TTS file after completion/failure.")
        if reserved:
            try:
                if target.is_file() and target.stat().st_size == 0:
                    target.unlink()
            except OSError:
                _LOGGER.warning("Could not remove an empty TTS destination reservation.")
