"""Create and validate deterministic SRT subtitles against measured audio time."""
from __future__ import annotations

import math
import os
import re
import tempfile
from pathlib import Path

from backend.config.settings import get_settings
from backend.utils.files import project_relative_path, resolve_project_path


class SubtitleGenerationError(RuntimeError):
    """Safe failure to create or validate a scene subtitle file."""


_TIMESTAMP = re.compile(r"^(\d{2,}):(\d{2}):(\d{2}),(\d{3})$")
_SENTENCE_END = re.compile(r"[.!?][\"'”’)}\]]*$")
_MAX_CUE_CHARS = 84
_MAX_LINE_CHARS = 42


def _timestamp_to_ms(value: str) -> int:
    match = _TIMESTAMP.fullmatch(value)
    if match is None:
        raise SubtitleGenerationError("SRT timestamp is malformed.")
    hours, minutes, seconds, millis = (int(part) for part in match.groups())
    if minutes > 59 or seconds > 59:
        raise SubtitleGenerationError("SRT timestamp is outside the clock format.")
    return (((hours * 60 + minutes) * 60 + seconds) * 1000) + millis


def _timestamp_from_ms(value: int) -> str:
    hours, remainder = divmod(value, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    seconds, millis = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def parse_srt(content: str, duration: float) -> list[dict[str, object]]:
    """Strictly parse generated SRT and verify ordered, bounded positive cues."""
    if not isinstance(content, str) or not content.strip():
        raise SubtitleGenerationError("Subtitle content is empty.")
    if (isinstance(duration, bool) or not isinstance(duration, (int, float))
            or not math.isfinite(float(duration)) or duration <= 0):
        raise SubtitleGenerationError("Subtitle duration must be finite and positive.")
    max_ms = math.floor(float(duration) * 1000 + 1e-9)
    if max_ms < 1:
        raise SubtitleGenerationError("Audio duration is shorter than SRT millisecond precision.")

    normalized = content.replace("\r\n", "\n").replace("\r", "\n").strip()
    blocks = normalized.split("\n\n")
    cues: list[dict[str, object]] = []
    previous_end = 0
    for expected_index, block in enumerate(blocks, start=1):
        lines = block.split("\n")
        if (len(lines) < 3 or lines[0] != str(expected_index)
                or " --> " not in lines[1]):
            raise SubtitleGenerationError("SRT cue structure or numbering is invalid.")
        start_text, end_text = lines[1].split(" --> ", 1)
        start_ms = _timestamp_to_ms(start_text)
        end_ms = _timestamp_to_ms(end_text)
        text_lines = lines[2:]
        if (not all(line.strip() for line in text_lines) or start_ms < previous_end
                or start_ms >= end_ms or end_ms > max_ms):
            raise SubtitleGenerationError("SRT cue ordering, text, or duration bounds are invalid.")
        cues.append({
            "index": expected_index,
            "start_ms": start_ms,
            "end_ms": end_ms,
            "text": "\n".join(text_lines),
        })
        previous_end = end_ms
    return cues


def _split_cues(narration: str) -> list[str]:
    words = narration.split()
    if not words:
        raise SubtitleGenerationError("Scene narration is empty.")
    cues: list[str] = []
    current = ""

    def flush() -> None:
        nonlocal current
        if current:
            cues.append(current)
            current = ""

    for word in words:
        # Break a single exceptionally long token without dropping characters.
        if len(word) > _MAX_CUE_CHARS:
            flush()
            for offset in range(0, len(word), _MAX_CUE_CHARS):
                cues.append(word[offset:offset + _MAX_CUE_CHARS])
            continue
        candidate = f"{current} {word}" if current else word
        if current:
            needs_flush = len(candidate) > _MAX_CUE_CHARS
            if not needs_flush:
                try:
                    _wrap_cue(candidate)
                except SubtitleGenerationError:
                    needs_flush = True
            if needs_flush:
                flush()
                candidate = word
        current = candidate
        if _SENTENCE_END.search(word) and len(current) >= _MAX_LINE_CHARS:
            flush()
    flush()
    return cues


def _wrap_cue(text: str) -> str:
    lines: list[str] = []
    line = ""
    for word in text.split():
        if len(word) > _MAX_LINE_CHARS:
            if line:
                lines.append(line)
                line = ""
            parts = [word[i:i + _MAX_LINE_CHARS]
                     for i in range(0, len(word), _MAX_LINE_CHARS)]
            lines.extend(parts[:-1])
            line = parts[-1]
        elif line and len(line) + len(word) + 1 > _MAX_LINE_CHARS:
            lines.append(line)
            line = word
        else:
            line = f"{line} {word}" if line else word
    if line:
        lines.append(line)
    if len(lines) > 2:
        raise SubtitleGenerationError("Subtitle cue cannot fit the supported two-line layout.")
    return "\n".join(lines)


def build_srt(narration: str, duration: float) -> str:
    """Build contiguous cues with millisecond timing proportional to cue text."""
    if not isinstance(narration, str):
        raise SubtitleGenerationError("Scene narration must be text.")
    if (isinstance(duration, bool) or not isinstance(duration, (int, float))
            or not math.isfinite(float(duration)) or duration <= 0):
        raise SubtitleGenerationError("Subtitle duration must be finite and positive.")
    total_ms = math.floor(float(duration) * 1000 + 1e-9)
    if total_ms < 1:
        raise SubtitleGenerationError("Audio duration is shorter than SRT millisecond precision.")

    cue_texts = _split_cues(narration.strip())
    if len(cue_texts) > total_ms:
        raise SubtitleGenerationError("Audio is too short to time each subtitle cue safely.")
    weights = [max(1, len(text)) for text in cue_texts]
    remaining_ms = total_ms - len(cue_texts)
    weight_total = sum(weights)
    exact_shares = [remaining_ms * weight / weight_total for weight in weights]
    extra_ms = [math.floor(share) for share in exact_shares]
    remainder = remaining_ms - sum(extra_ms)
    order = sorted(range(len(cue_texts)),
                   key=lambda index: (-(exact_shares[index] - extra_ms[index]), index))
    for index in order[:remainder]:
        extra_ms[index] += 1
    durations_ms = [1 + extra for extra in extra_ms]

    blocks = []
    start_ms = 0
    for index, (text, cue_ms) in enumerate(zip(cue_texts, durations_ms), start=1):
        end_ms = start_ms + cue_ms
        blocks.append(
            f"{index}\n{_timestamp_from_ms(start_ms)} --> {_timestamp_from_ms(end_ms)}\n"
            f"{_wrap_cue(text)}"
        )
        start_ms = end_ms
    content = "\n\n".join(blocks) + "\n"
    parse_srt(content, duration)
    return content


def generate_subtitles(
    scene_id: str, narration: str, duration: float, output_path: str,
) -> str:
    """Write one scene's deterministic SRT without overwriting an existing file."""
    if not isinstance(scene_id, str) or re.fullmatch(r"SCN_[0-9]{6}", scene_id) is None:
        raise SubtitleGenerationError("A canonical scene ID is required.")
    if not isinstance(output_path, str) or not output_path.strip():
        raise SubtitleGenerationError("A subtitle output path is required.")
    content = build_srt(narration, duration)
    try:
        path = resolve_project_path(output_path) if not Path(output_path).is_absolute() else Path(output_path).resolve()
        generated_root = get_settings().generated_root.resolve()
        path.relative_to(generated_root)
        relative_path = project_relative_path(path)
    except (TypeError, ValueError, OSError) as exc:
        raise SubtitleGenerationError("Subtitle output must be inside the generated project directory.") from exc
    if path.suffix.lower() != ".srt":
        raise SubtitleGenerationError("Subtitle output must use the SRT format.")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        raise SubtitleGenerationError("Subtitle output already exists and will not be overwritten.")

    temporary: Path | None = None
    reserved = False
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", suffix=".tmp.srt",
            prefix=f".{path.stem}.", dir=path.parent, delete=False,
        ) as handle:
            temporary = Path(handle.name)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        parse_srt(temporary.read_text(encoding="utf-8"), duration)
        try:
            with path.open("xb"):
                reserved = True
        except FileExistsError as exc:
            raise SubtitleGenerationError("Subtitle output appeared and will not be overwritten.") from exc
        os.replace(temporary, path)
        temporary = None
        reserved = False
        return relative_path
    except SubtitleGenerationError:
        raise
    except OSError as exc:
        raise SubtitleGenerationError("Subtitle file could not be safely published.") from exc
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
        if reserved:
            try:
                if path.is_file() and path.stat().st_size == 0:
                    path.unlink()
            except OSError:
                pass
