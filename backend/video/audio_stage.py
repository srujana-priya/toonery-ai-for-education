"""Generate, persist, and verify plan-scoped narration audio assets."""
from __future__ import annotations

import json
import logging
import math
import os
import shutil
import tempfile
import wave
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config.settings import get_settings
from backend.database import repositories
from backend.database.models import GeneratedAsset, GenerationJob, VideoPlan, VideoScene
from backend.utils.files import get_lesson_directory, project_relative_path, resolve_project_path
from backend.utils.ids import generate_asset_id
from backend.video.tts_engine import AudioGenerationError, generate_audio, probe_audio_duration
from backend.video.render_profiles import persisted_plan_envelope_valid


AUDIO_DURATION_TOLERANCE_SECONDS = 0.05
BEAT_AUDIO_DURATION_TOLERANCE_SECONDS = AUDIO_DURATION_TOLERANCE_SECONDS
_PLAN_FIELDS = {"video_plan_id", "lesson_id", "student_id", "title", "scenes", "status"}
_SCENE_FIELDS = {
    "scene_id", "sequence_number", "purpose", "narration", "visuals",
    "target_duration", "transitions", "emphasis",
}


class AudioStageError(RuntimeError):
    """A plan cannot produce or verify a complete persisted audio checkpoint."""


_LOGGER = logging.getLogger(__name__)


@contextmanager
def _job_file_lock(path: Path) -> Iterator[None]:
    """Serialize explicit same-job audio recovery on the local filesystem."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as lock_file:
        lock_file.seek(0, os.SEEK_END)
        if lock_file.tell() == 0:
            lock_file.write(b"\0")
            lock_file.flush()
        lock_file.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            if os.name == "nt":
                lock_file.seek(0)
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def _audio_location(job: GenerationJob, plan: VideoPlan, scene: VideoScene) -> tuple[Path, str]:
    if not (job.video_plan_id == plan.video_plan_id and plan.lesson_id == job.lesson_id
            and plan.student_id == job.student_id and scene.video_plan_id == plan.video_plan_id
            and scene.lesson_id == job.lesson_id):
        raise AudioStageError("Audio ownership does not match the generation job.")
    base = get_lesson_directory(job.student_id, job.lesson_id)
    directory = (base / "audio" / plan.video_plan_id / "scenes"
                 / f"scene_{scene.sequence_number:06d}")
    target = (directory / f"scene_{scene.sequence_number:06d}.wav").resolve()
    target.relative_to(base)
    return target, project_relative_path(target)


def _scene_from_row(row: VideoScene) -> dict:
    try:
        return {
            "scene_id": row.scene_id,
            "sequence_number": row.sequence_number,
            "purpose": row.purpose,
            "narration": row.narration,
            "visuals": json.loads(row.visual_json),
            "target_duration": row.target_duration,
            "transitions": json.loads(row.transitions_json),
            "emphasis": json.loads(row.emphasis_json),
        }
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise AudioStageError("Persisted scene data is invalid.") from exc


def _row_scene_matches(row_scene: dict, stored_scene: dict) -> bool:
    base = set(_SCENE_FIELDS)
    if set(stored_scene) not in (base, base | {"beats"}):
        return False
    projection = {key: stored_scene[key] for key in base}
    return row_scene == projection


def _validate_beat_definition(scene: dict) -> None:
    beats = scene.get("beats")
    if not isinstance(beats, list) or not beats:
        raise AudioStageError("Persisted scene beat data is invalid.")
    if any(not isinstance(beat, dict) or not isinstance(beat.get("narration"), str)
           or not beat["narration"].strip() for beat in beats):
        raise AudioStageError("Persisted scene narration beat is invalid.")
    if " ".join(beat["narration"].strip() for beat in beats) != scene.get("narration"):
        raise AudioStageError("Beat narration does not match the persisted scene narration.")
    visual_cursor = emphasis_cursor = 0
    for beat in beats:
        expected = {"narration", "visual_start", "visual_end", "emphasis_start", "emphasis_end"}
        if set(beat) != expected:
            raise AudioStageError("Persisted scene beat ranges are invalid.")
        for start_key, end_key, cursor, limit in (
            ("visual_start", "visual_end", visual_cursor, len(scene["visuals"])),
            ("emphasis_start", "emphasis_end", emphasis_cursor, len(scene["emphasis"])),
        ):
            start, end = beat[start_key], beat[end_key]
            if (isinstance(start, bool) or not isinstance(start, int) or start != cursor
                    or isinstance(end, bool) or not isinstance(end, int) or not start <= end <= limit):
                raise AudioStageError("Persisted scene beat operation ranges are invalid.")
        visual_cursor = beat["visual_end"]
        emphasis_cursor = beat["emphasis_end"]
    if visual_cursor != len(scene["visuals"]) or emphasis_cursor != len(scene["emphasis"]):
        raise AudioStageError("Persisted scene beat ranges do not cover all operations.")


def _validate_beat_timing(scene: dict, timing: object, duration: float) -> list[dict]:
    beats = scene.get("beats")
    if not isinstance(beats, list) or not isinstance(timing, list) or len(timing) != len(beats):
        raise AudioStageError("Persisted measured beat timing is incomplete.")
    if (isinstance(duration, bool) or not isinstance(duration, (int, float))
            or not math.isfinite(float(duration)) or duration <= 0):
        raise AudioStageError("Combined scene audio duration is invalid.")
    cursor = 0.0
    normalized = []
    for index, item in enumerate(timing):
        if not isinstance(item, dict) or set(item) != {"beat_index", "start_seconds", "end_seconds"}:
            raise AudioStageError("Persisted measured beat timing is malformed.")
        start, end = item["start_seconds"], item["end_seconds"]
        if (isinstance(item["beat_index"], bool) or not isinstance(item["beat_index"], int)
                or item["beat_index"] != index
                or isinstance(start, bool) or not isinstance(start, (int, float))
                or isinstance(end, bool) or not isinstance(end, (int, float))
                or not math.isfinite(float(start)) or not math.isfinite(float(end))
                or abs(float(start) - cursor) > 1e-9 or float(end) <= float(start)):
            raise AudioStageError("Persisted measured beat timing is not ordered and contiguous.")
        normalized.append({"beat_index": index, "start_seconds": float(start),
                           "end_seconds": float(end)})
        cursor = float(end)
    if abs(cursor - duration) > BEAT_AUDIO_DURATION_TOLERANCE_SECONDS:
        raise AudioStageError("Measured beat timing disagrees with combined scene audio duration.")
    return normalized


def _load_audio_records(db: Session, generation_job_id: str):
    job = db.get(GenerationJob, generation_job_id)
    if (job is None or job.job_type != "VIDEO" or job.status != "GENERATING_AUDIO"
            or not job.video_plan_id):
        raise AudioStageError("Video job is not at the audio-generation stage.")
    plan = db.get(VideoPlan, job.video_plan_id)
    if (plan is None or plan.video_plan_id != job.video_plan_id
            or plan.student_id != job.student_id or plan.lesson_id != job.lesson_id
            or plan.status != "VALIDATED"):
        raise AudioStageError("Persisted video-plan ownership is invalid.")
    try:
        payload = json.loads(plan.plan_json)
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise AudioStageError("Persisted video-plan data is invalid.") from exc
    if (not persisted_plan_envelope_valid(payload, allow_beat_timing=True)
            or payload.get("video_plan_id") != plan.video_plan_id
            or payload.get("student_id") != job.student_id
            or payload.get("lesson_id") != job.lesson_id
            or payload.get("status") != "VALIDATED"
            or not isinstance(payload.get("input_snapshot"), dict)
            or not isinstance(payload.get("scenes"), list)
            or not payload["scenes"]):
        raise AudioStageError("Persisted video-plan metadata is inconsistent.")

    rows = repositories.get_video_scenes(db, plan.video_plan_id)
    planned = payload["scenes"]
    timing_map = payload.get("beat_timing", {})
    if (not isinstance(timing_map, dict)
            or any(not isinstance(key, str) for key in timing_map)
            or not {row.scene_id for row in rows}.issuperset(timing_map)):
        raise AudioStageError("Persisted beat timing ownership is invalid.")
    if len(rows) != len(planned):
        raise AudioStageError("Persisted plan and scene records do not match.")
    for index, (row, scene) in enumerate(zip(rows, planned), start=1):
        if (row.video_plan_id != plan.video_plan_id or row.lesson_id != job.lesson_id
                or row.sequence_number != index or row.status not in {"VALIDATED", "AUDIO_GENERATED"}
                or not isinstance(scene, dict) or not _row_scene_matches(_scene_from_row(row), scene)
                or scene.get("scene_id") != row.scene_id or scene.get("sequence_number") != index
                or (row.status == "AUDIO_GENERATED" and ("beats" in scene) != (row.scene_id in timing_map))
                or (row.status == "VALIDATED" and row.scene_id in timing_map)):
            raise AudioStageError("Persisted scene ownership, order, or content is inconsistent.")
        if "beats" in scene:
            _validate_beat_definition(scene)
            if row.status == "AUDIO_GENERATED":
                if not isinstance(row.actual_duration, (int, float)) or isinstance(row.actual_duration, bool):
                    raise AudioStageError("Persisted scene audio duration is invalid.")
                _validate_beat_timing(scene, timing_map.get(row.scene_id), float(row.actual_duration))
        elif row.scene_id in timing_map:
            raise AudioStageError("Legacy scene has unexpected beat timing metadata.")
        if not isinstance(row.narration, str) or not row.narration.strip():
            raise AudioStageError("A scene has no narration to synthesize.")
    return job, plan, rows, payload


def _assets_for_scene(db: Session, scene_id: str) -> list[GeneratedAsset]:
    return list(db.scalars(select(GeneratedAsset).where(
        GeneratedAsset.scene_id == scene_id,
        GeneratedAsset.asset_type == "AUDIO",
    )).all())


def _verify_audio_asset(
    job: GenerationJob, plan: VideoPlan, scene: VideoScene,
    asset: GeneratedAsset, target: Path, relative_path: str,
    planned_scene: dict | None = None, beat_timing: object = None,
) -> float:
    if (asset.student_id != job.student_id or asset.lesson_id != job.lesson_id
            or asset.video_plan_id != plan.video_plan_id or asset.scene_id != scene.scene_id
            or asset.file_path != relative_path or scene.status != "AUDIO_GENERATED"):
        raise AudioStageError("Persisted audio asset ownership or status is inconsistent.")
    try:
        resolved = resolve_project_path(asset.file_path)
    except (TypeError, ValueError, OSError) as exc:
        raise AudioStageError("Persisted audio asset path is invalid.") from exc
    if resolved != target or not target.is_file() or target.stat().st_size <= 0:
        raise AudioStageError("Persisted audio file is missing or empty.")
    if asset.file_size != target.stat().st_size:
        raise AudioStageError("Persisted audio file size does not match its asset record.")
    if (not isinstance(scene.actual_duration, (int, float))
            or isinstance(scene.actual_duration, bool)
            or not math.isfinite(float(scene.actual_duration)) or scene.actual_duration <= 0):
        raise AudioStageError("Persisted scene audio duration is invalid.")
    measured = probe_audio_duration(target)
    if abs(measured - float(scene.actual_duration)) > AUDIO_DURATION_TOLERANCE_SECONDS:
        raise AudioStageError("Measured and persisted audio durations disagree.")
    if planned_scene is not None and "beats" in planned_scene:
        _validate_beat_timing(planned_scene, beat_timing, measured)
    return measured


def _verified_set(db: Session, job: GenerationJob, plan: VideoPlan,
                  scenes: list[VideoScene], plan_payload: dict) -> None:
    planned_by_id = {scene["scene_id"]: scene for scene in plan_payload["scenes"]}
    timing_map = plan_payload.get("beat_timing", {})
    for scene in scenes:
        target, relative_path = _audio_location(job, plan, scene)
        candidates = _assets_for_scene(db, scene.scene_id)
        if len(candidates) != 1:
            raise AudioStageError("Expected exactly one persisted audio asset per scene.")
        planned_scene = planned_by_id[scene.scene_id]
        _verify_audio_asset(job, plan, scene, candidates[0], target, relative_path,
                            planned_scene, timing_map.get(scene.scene_id))


def _persist_audio_asset(
    db: Session, job: GenerationJob, plan: VideoPlan, scene: VideoScene,
    target: Path, relative_path: str, duration: float,
    beat_timing: list[dict] | None = None,
) -> None:
    now = datetime.now(timezone.utc)
    asset = GeneratedAsset(
        asset_id=generate_asset_id(),
        student_id=job.student_id,
        lesson_id=job.lesson_id,
        video_plan_id=plan.video_plan_id,
        scene_id=scene.scene_id,
        asset_type="AUDIO",
        file_path=relative_path,
        file_size=target.stat().st_size,
        created_at=now,
    )
    scene.actual_duration = duration
    scene.status = "AUDIO_GENERATED"
    scene.updated_at = now
    if beat_timing is not None:
        try:
            payload = json.loads(plan.plan_json)
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise AudioStageError("Persisted video-plan data is invalid.") from exc
        measured = payload.get("beat_timing")
        if measured is None:
            measured = {}
        if not isinstance(measured, dict) or scene.scene_id in measured:
            raise AudioStageError("Beat timing metadata cannot be safely recorded.")
        measured[scene.scene_id] = beat_timing
        payload["beat_timing"] = measured
        plan.plan_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        plan.updated_at = now
        db.add(plan)
    repositories.create_generated_asset(db, asset)
    repositories.update_video_scene(db, scene)
    # The file is published first; its asset and scene metadata commit together.
    db.commit()


def _generate_beat_audio(
    scene: VideoScene, planned_scene: dict, target: Path,
) -> tuple[float, list[dict]]:
    """Synthesize individual beat WAVs and publish their one combined scene WAV."""
    beats = planned_scene["beats"]
    stage_dir = Path(tempfile.mkdtemp(prefix=f".{scene.scene_id}.beats-", dir=target.parent))
    segment_paths: list[Path] = []
    timings: list[dict] = []
    combined_path = stage_dir / "combined.wav"
    reserved = False
    try:
        cursor = 0.0
        wave_params = None
        for index, beat in enumerate(beats):
            segment = stage_dir / f"beat_{index:04d}.wav"
            relative = project_relative_path(segment)
            result = generate_audio(scene.scene_id, beat["narration"], relative)
            if not isinstance(result, dict) or set(result) != {"audio_path", "actual_duration"}:
                raise AudioStageError("TTS returned an invalid narration-beat result.")
            if result.get("audio_path") != relative or not segment.is_file() or segment.stat().st_size <= 0:
                raise AudioStageError("TTS did not publish the expected narration-beat WAV.")
            measured = probe_audio_duration(segment)
            reported = result.get("actual_duration")
            if (isinstance(reported, bool) or not isinstance(reported, (int, float))
                    or not math.isfinite(float(reported)) or reported <= 0
                    or abs(float(reported) - measured) > AUDIO_DURATION_TOLERANCE_SECONDS):
                raise AudioStageError("TTS beat duration does not match its measured WAV.")
            try:
                with wave.open(str(segment), "rb") as wav:
                    params = wav.getparams()
                    if params.nframes <= 0 or params.framerate <= 0:
                        raise AudioStageError("Narration-beat WAV metadata is invalid.")
                    signature = (params.nchannels, params.sampwidth, params.framerate,
                                 params.comptype, params.compname)
                    if wave_params is None:
                        wave_params = (params, signature)
                    elif signature != wave_params[1]:
                        raise AudioStageError("Narration-beat WAV formats cannot be concatenated safely.")
            except (wave.Error, EOFError, OSError) as exc:
                raise AudioStageError("Narration-beat WAV is unreadable.") from exc
            segment_paths.append(segment)
            timings.append({"beat_index": index, "start_seconds": cursor,
                            "end_seconds": cursor + measured})
            cursor += measured

        if wave_params is None:
            raise AudioStageError("Scene has no narration beats to synthesize.")
        params = wave_params[0]
        with wave.open(str(combined_path), "wb") as output:
            output.setnchannels(params.nchannels)
            output.setsampwidth(params.sampwidth)
            output.setframerate(params.framerate)
            output.setcomptype(params.comptype, params.compname)
            for segment in segment_paths:
                with wave.open(str(segment), "rb") as source:
                    while True:
                        frames = source.readframes(8192)
                        if not frames:
                            break
                        output.writeframesraw(frames)
        combined_duration = probe_audio_duration(combined_path)
        if abs(combined_duration - cursor) > BEAT_AUDIO_DURATION_TOLERANCE_SECONDS:
            raise AudioStageError("Combined scene audio does not match the measured beat-duration sum.")
        # The final scene path is the existing one-AUDIO-asset location. Reserve
        # it exclusively before replacing our own empty marker with staged WAV.
        try:
            with target.open("xb"):
                reserved = True
        except FileExistsError as exc:
            raise AudioStageError("An unrecorded audio file blocks safe publication.") from exc
        os.replace(combined_path, target)
        reserved = False
        return combined_duration, timings
    except AudioGenerationError as exc:
        raise AudioStageError("Narration beat audio generation failed.") from exc
    finally:
        if reserved:
            try:
                if target.is_file() and target.stat().st_size == 0:
                    target.unlink()
            except OSError:
                _LOGGER.warning("audio output reservation cleanup failed (scene=%s)", scene.scene_id)
        try:
            shutil.rmtree(stage_dir)
        except OSError as exc:
            _LOGGER.warning("beat audio staging cleanup failed (scene=%s, error=%s)",
                            scene.scene_id, type(exc).__name__)


def generate_or_verify_scene_audio(db: Session, generation_job_id: str) -> None:
    """Generate missing safe outputs, verify the complete set, then advance.

    Interrupted calls remain at GENERATING_AUDIO and can be explicitly invoked
    again. Published paths without matching asset rows are preserved and fail.
    """
    job = db.get(GenerationJob, generation_job_id)
    if job is None or job.status != "GENERATING_AUDIO":
        raise AudioStageError("Video job is not at the audio-generation stage.")
    lock_path = (get_settings().generated_root.resolve() / ".audio-locks"
                 / f"{generation_job_id}.lock")
    with _job_file_lock(lock_path):
        db.expire_all()
        job, plan, scenes, payload = _load_audio_records(db, generation_job_id)
        db.rollback()
        for scene_index, scene in enumerate(scenes):
            target, relative_path = _audio_location(job, plan, scene)
            target.parent.mkdir(parents=True, exist_ok=True)
            planned_scene = payload["scenes"][scene_index]
            timing_map = payload.get("beat_timing", {})
            candidates = _assets_for_scene(db, scene.scene_id)
            if candidates:
                if len(candidates) != 1:
                    raise AudioStageError("Duplicate audio asset records exist for a scene.")
                _verify_audio_asset(
                    job, plan, scene, candidates[0], target, relative_path,
                    planned_scene, timing_map.get(scene.scene_id),
                )
                db.rollback()
                continue
            db.rollback()
            if target.exists():
                raise AudioStageError("An unrecorded audio file blocks safe generation.")
            if scene.status != "VALIDATED" or scene.actual_duration is not None:
                raise AudioStageError("Scene audio metadata exists without its asset record.")

            beat_timing = None
            if "beats" in planned_scene:
                measured, beat_timing = _generate_beat_audio(scene, planned_scene, target)
            else:
                try:
                    result = generate_audio(scene.scene_id, scene.narration, relative_path)
                except AudioGenerationError as exc:
                    raise AudioStageError("Scene narration audio generation failed.") from exc
                if not isinstance(result, dict) or set(result) != {"audio_path", "actual_duration"}:
                    raise AudioStageError("TTS returned an invalid result envelope.")
                if result.get("audio_path") != relative_path:
                    raise AudioStageError("TTS returned an unexpected audio path.")
                if not target.is_file() or target.stat().st_size <= 0:
                    raise AudioStageError("TTS returned without publishing a readable audio file.")
                measured = probe_audio_duration(target)
                claimed = result.get("actual_duration")
                if (not isinstance(claimed, (int, float)) or isinstance(claimed, bool)
                        or not math.isfinite(float(claimed)) or claimed <= 0
                        or abs(float(claimed) - measured) > AUDIO_DURATION_TOLERANCE_SECONDS):
                    raise AudioStageError("TTS duration does not match the measured audio file.")

            # Refresh after the external engine work; do not hold a DB transaction
            # while SAPI speaks or writes the WAV.
            db.expire_all()
            current_job, current_plan, current_scenes, _ = _load_audio_records(db, generation_job_id)
            current_scene = current_scenes[scene.sequence_number - 1]
            if (current_plan.video_plan_id != plan.video_plan_id
                    or current_scene.scene_id != scene.scene_id
                    or current_scene.status != "VALIDATED"):
                raise AudioStageError("Audio job state changed during TTS generation.")
            try:
                _persist_audio_asset(
                    db, current_job, current_plan, current_scene,
                    target, relative_path, measured, beat_timing,
                )
            except Exception as exc:
                db.rollback()
                raise AudioStageError("Audio metadata could not be persisted safely.") from exc
            db.rollback()

        db.expire_all()
        job, plan, scenes, payload = _load_audio_records(db, generation_job_id)
        _verified_set(db, job, plan, scenes, payload)
        from backend.jobs.generation_job import update_generation_job_status
        update_generation_job_status(
            db, generation_job_id, "RENDERING_SCENES", job.progress_percent
        )
        db.commit()
