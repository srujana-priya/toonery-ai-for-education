"""Verify and checkpoint the ordered media pairings for a video job."""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config.settings import get_settings
from backend.database import repositories
from backend.database.models import GeneratedAsset, GenerationJob, VideoPlan, VideoScene
from backend.utils.files import (
    get_scene_file_path,
    project_relative_path,
    resolve_project_path,
)
from backend.video.audio_stage import _audio_location, _validate_beat_timing
from backend.video.render_profiles import persisted_plan_envelope_valid
from backend.video.scene_preview import _safe_id
from backend.video.scene_render_stage import _find_rendered_asset, _job_file_lock, _scene_video_location
from backend.video.synchronizer import (
    SceneSynchronizationError,
    synchronize_scene,
)
from backend.video.tts_engine import probe_audio_duration


_PLAN_FIELDS = {"video_plan_id", "lesson_id", "student_id", "title", "scenes", "status"}
_SCENE_FIELDS = {
    "scene_id", "sequence_number", "purpose", "narration", "visuals",
    "target_duration", "transitions", "emphasis",
}


class SynchronizationStageError(RuntimeError):
    """The complete ordered media pairing could not be verified safely."""


def _load_records(db: Session, generation_job_id: str):
    job = db.get(GenerationJob, generation_job_id)
    if (job is None or job.job_type != "VIDEO" or job.status != "ASSEMBLING"
            or not _safe_id(job.generation_job_id, "JOB")
            or not _safe_id(job.student_id, "STU")
            or not _safe_id(job.lesson_id, "LES")
            or not _safe_id(job.video_plan_id, "VPL")):
        raise SynchronizationStageError("Video job is unavailable or outside synchronization.")
    plan = db.get(VideoPlan, job.video_plan_id)
    if (plan is None or plan.student_id != job.student_id
            or plan.lesson_id != job.lesson_id or plan.status != "VALIDATED"):
        raise SynchronizationStageError("Persisted video-plan ownership is invalid.")
    try:
        plan_payload = json.loads(plan.plan_json)
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise SynchronizationStageError("Persisted video-plan JSON is invalid.") from exc
    if (not persisted_plan_envelope_valid(plan_payload, allow_beat_timing=True)
            or plan_payload.get("video_plan_id") != plan.video_plan_id
            or plan_payload.get("lesson_id") != job.lesson_id
            or plan_payload.get("student_id") != job.student_id
            or plan_payload.get("status") != "VALIDATED"
            or not isinstance(plan_payload.get("input_snapshot"), dict)
            or not isinstance(plan_payload.get("scenes"), list)
            or not plan_payload["scenes"]):
        raise SynchronizationStageError("Persisted plan metadata is inconsistent.")

    rows = repositories.get_video_scenes(db, plan.video_plan_id)
    planned_scenes = plan_payload["scenes"]
    beat_timing = plan_payload.get("beat_timing", {})
    if not isinstance(beat_timing, dict):
        raise SynchronizationStageError("Persisted beat timing metadata is invalid.")
    if len(rows) != len(planned_scenes):
        raise SynchronizationStageError("Persisted plan and scene records do not match.")
    scene_dicts: list[dict] = []
    for sequence, (row, planned) in enumerate(zip(rows, planned_scenes), start=1):
        try:
            scene = {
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
            raise SynchronizationStageError("Persisted scene JSON is invalid.") from exc
        if (row.video_plan_id != plan.video_plan_id or row.lesson_id != job.lesson_id
                or row.sequence_number != sequence or row.status not in {"RENDERED", "SYNCHRONIZED"}
                or not isinstance(planned, dict)
                or set(planned) not in (_SCENE_FIELDS, _SCENE_FIELDS | {"beats"})
                or {key: planned[key] for key in _SCENE_FIELDS} != scene
                or not isinstance(row.actual_duration, (int, float))
                or isinstance(row.actual_duration, bool)
                or not math.isfinite(float(row.actual_duration)) or row.actual_duration <= 0):
            raise SynchronizationStageError("Persisted scene ownership, order, or state is invalid.")
        if "beats" in planned:
            if row.scene_id not in beat_timing:
                raise SynchronizationStageError("Measured beat timing is missing for a scene.")
            try:
                _validate_beat_timing(planned, beat_timing[row.scene_id], float(row.actual_duration))
            except Exception as exc:
                raise SynchronizationStageError("Persisted measured beat timing is invalid.") from exc
        elif row.scene_id in beat_timing:
            raise SynchronizationStageError("Legacy scene has unexpected beat timing metadata.")
        scene["actual_duration"] = float(row.actual_duration)
        scene["status"] = row.status
        scene_dicts.append(scene)
    return job, plan, rows, scene_dicts


def _assets(db: Session, scene_id: str, kind: str) -> list[GeneratedAsset]:
    return list(db.scalars(select(GeneratedAsset).where(
        GeneratedAsset.scene_id == scene_id,
        GeneratedAsset.asset_type == kind,
    )).all())


def _verify_asset_record(
    asset: GeneratedAsset, job: GenerationJob, plan: VideoPlan,
    scene: VideoScene, kind: str, path: Path, relative: str,
) -> None:
    if (asset.student_id != job.student_id or asset.lesson_id != job.lesson_id
            or asset.video_plan_id != plan.video_plan_id or asset.scene_id != scene.scene_id
            or asset.asset_type != kind or asset.file_path != relative):
        raise SynchronizationStageError(f"Persisted {kind} asset ownership or path is invalid.")
    try:
        resolved = resolve_project_path(asset.file_path)
        actual_size = path.stat().st_size
    except (TypeError, ValueError, OSError) as exc:
        raise SynchronizationStageError(f"Persisted {kind} asset path is invalid.") from exc
    if resolved != path or not path.is_file() or actual_size <= 0 or asset.file_size != actual_size:
        raise SynchronizationStageError(f"Persisted {kind} asset does not match its file.")


def _sync_all(db: Session, generation_job_id: str) -> list[dict]:
    job, plan, rows, scenes = _load_records(db, generation_job_id)
    db.rollback()
    settings = get_settings()
    results: list[dict] = []
    total_duration = 0.0
    for row, scene in zip(rows, scenes):
        audio_path, audio_relative = _audio_location(job, plan, row)
        video_path, video_relative = _scene_video_location(job, plan, row)
        subtitle_path = get_scene_file_path(
            job.student_id, job.lesson_id, row.sequence_number, "srt"
        ).resolve()
        subtitle_relative = project_relative_path(subtitle_path)

        audio_assets = _assets(db, row.scene_id, "AUDIO")
        subtitle_assets = _assets(db, row.scene_id, "SUBTITLE")
        if len(audio_assets) != 1 or len(subtitle_assets) != 1:
            raise SynchronizationStageError("Expected one recorded AUDIO and SUBTITLE asset per scene.")
        try:
            video_asset = _find_rendered_asset(
                db, job, plan, row, video_relative,
            )
        except Exception as exc:
            raise SynchronizationStageError("Rendered VIDEO asset record is invalid.") from exc
        if video_asset is None:
            raise SynchronizationStageError("A recorded rendered VIDEO asset is missing.")

        _verify_asset_record(
            audio_assets[0], job, plan, row, "AUDIO", audio_path, audio_relative,
        )
        _verify_asset_record(
            video_asset, job, plan, row, "VIDEO", video_path, video_relative,
        )
        _verify_asset_record(
            subtitle_assets[0], job, plan, row, "SUBTITLE", subtitle_path, subtitle_relative,
        )
        try:
            earlier_probe = probe_audio_duration(audio_path, settings.ffprobe_path)
            result = synchronize_scene(
                scene,
                {"audio_path": audio_relative, "measured_duration": earlier_probe},
                video_relative,
                subtitle_relative,
            )
        except Exception as exc:
            raise SynchronizationStageError("Scene media pairing failed synchronization checks.") from exc
        if (not isinstance(result, dict) or result.get("scene_id") != row.scene_id
                or result.get("video_path") != video_relative
                or result.get("audio_path") != audio_relative
                or result.get("subtitle_path") != subtitle_relative
                or result.get("synchronized") is not True
                or not isinstance(result.get("actual_duration"), (int, float))
                or isinstance(result.get("actual_duration"), bool)
                or not math.isfinite(float(result["actual_duration"]))
                or float(result["actual_duration"]) <= 0):
            raise SynchronizationStageError("Synchronizer returned an invalid result.")
        total_duration += float(result["actual_duration"])
        if not math.isfinite(total_duration):
            raise SynchronizationStageError("Combined logical timeline duration is invalid.")
        results.append(result)

    # Scene sequences are already checked as 1..N in _load_records. Prefix sums
    # therefore describe a contiguous logical timeline without making a media file.
    if not results or total_duration <= 0:
        raise SynchronizationStageError("The plan has no valid synchronized scene timeline.")

    db.expire_all()
    current_job, current_plan, current_rows, _ = _load_records(db, generation_job_id)
    if (current_job.status != "ASSEMBLING" or current_plan.video_plan_id != plan.video_plan_id
            or [item.scene_id for item in current_rows] != [item.scene_id for item in rows]):
        raise SynchronizationStageError("Video synchronization state changed during verification.")
    changed = False
    for row in current_rows:
        if row.status != "SYNCHRONIZED":
            row.status = "SYNCHRONIZED"
            row.updated_at = datetime.now(timezone.utc)
            repositories.update_video_scene(db, row)
            changed = True
    if changed:
        try:
            db.commit()
        except Exception as exc:
            db.rollback()
            raise SynchronizationStageError("Scene synchronization state could not be persisted.") from exc
        db.expire_all()
        saved_rows = repositories.get_video_scenes(db, plan.video_plan_id)
        if (len(saved_rows) != len(rows)
                or any(row.status != "SYNCHRONIZED" for row in saved_rows)):
            raise SynchronizationStageError("Persisted synchronization checkpoint is incomplete.")
    else:
        db.rollback()
    return results


def synchronize_or_verify_video_job(db: Session, generation_job_id: str) -> None:
    """Verify and record the complete synchronization checkpoint for a job."""
    if not _safe_id(generation_job_id, "JOB"):
        raise SynchronizationStageError("Video job identifier is invalid.")
    job = db.get(GenerationJob, generation_job_id)
    if job is None or job.status != "ASSEMBLING":
        raise SynchronizationStageError("Video job is not at the synchronization stage.")
    lock_path = get_settings().generated_root.resolve() / ".synchronization-locks" / f"{generation_job_id}.lock"
    try:
        with _job_file_lock(lock_path):
            db.expire_all()
            _sync_all(db, generation_job_id)
    except SynchronizationStageError:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        raise SynchronizationStageError("Video synchronization could not be safely completed.") from exc
