"""Generate, persist, and verify scene subtitle assets for a video job."""
from __future__ import annotations

import json
import math
import os
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config.settings import get_settings
from backend.database import repositories
from backend.database.models import GeneratedAsset, GenerationJob, VideoPlan, VideoScene
from backend.utils.files import get_scene_file_path, project_relative_path, resolve_project_path
from backend.utils.ids import generate_asset_id
from backend.video.audio_stage import (
    AUDIO_DURATION_TOLERANCE_SECONDS,
    _audio_location,
    _validate_beat_timing,
)
from backend.video.scene_preview import _safe_id
from backend.video.scene_render_stage import (
    _find_rendered_asset,
    _job_file_lock,
    _scene_video_location,
    _verified_audio_durations,
    _verify_video_asset,
)
from backend.video.subtitle_generator import (
    SubtitleGenerationError,
    build_srt,
    generate_subtitles,
    parse_srt,
)
from backend.video.tts_engine import probe_audio_duration
from backend.video.render_profiles import persisted_plan_envelope_valid


_PLAN_FIELDS = {"video_plan_id", "lesson_id", "student_id", "title", "scenes", "status"}
_SCENE_FIELDS = {
    "scene_id", "sequence_number", "purpose", "narration", "visuals",
    "target_duration", "transitions", "emphasis",
}


class SubtitleStageError(RuntimeError):
    """The subtitle checkpoint could not be generated or verified safely."""


def _load_records(db: Session, generation_job_id: str):
    job = db.get(GenerationJob, generation_job_id)
    if (job is None or job.job_type != "VIDEO" or job.status != "GENERATING_SUBTITLES"
            or not _safe_id(job.generation_job_id, "JOB")
            or not _safe_id(job.student_id, "STU")
            or not _safe_id(job.lesson_id, "LES")
            or not _safe_id(job.video_plan_id, "VPL")):
        raise SubtitleStageError("Video job is unavailable or outside subtitle generation.")
    plan = db.get(VideoPlan, job.video_plan_id)
    if (plan is None or plan.student_id != job.student_id or plan.lesson_id != job.lesson_id
            or plan.status != "VALIDATED"):
        raise SubtitleStageError("Persisted video-plan ownership is invalid.")
    try:
        payload = json.loads(plan.plan_json)
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise SubtitleStageError("Persisted video-plan JSON is invalid.") from exc
    if (not persisted_plan_envelope_valid(payload, allow_beat_timing=True)
            or payload.get("video_plan_id") != plan.video_plan_id
            or payload.get("student_id") != job.student_id
            or payload.get("lesson_id") != job.lesson_id
            or payload.get("status") != "VALIDATED"
            or not isinstance(payload.get("input_snapshot"), dict)
            or not isinstance(payload.get("scenes"), list)
            or not payload["scenes"]):
        raise SubtitleStageError("Persisted video-plan metadata is inconsistent.")
    rows = repositories.get_video_scenes(db, plan.video_plan_id)
    beat_timing = payload.get("beat_timing", {})
    if not isinstance(beat_timing, dict):
        raise SubtitleStageError("Persisted beat timing metadata is invalid.")
    if len(rows) != len(payload["scenes"]):
        raise SubtitleStageError("Persisted plan and scene records do not match.")
    scenes = []
    for index, (row, stored) in enumerate(zip(rows, payload["scenes"]), start=1):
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
            raise SubtitleStageError("Persisted scene JSON is invalid.") from exc
        if (row.video_plan_id != plan.video_plan_id or row.lesson_id != job.lesson_id
                or row.sequence_number != index or row.status != "RENDERED"
                or not _safe_id(row.scene_id, "SCN") or not isinstance(stored, dict)
                or set(stored) not in (_SCENE_FIELDS, _SCENE_FIELDS | {"beats"})
                or stored.get("scene_id") != row.scene_id
                or stored.get("sequence_number") != index
                or {key: stored[key] for key in _SCENE_FIELDS} != scene):
            raise SubtitleStageError("Persisted scene ownership, order, or content is inconsistent.")
        if not isinstance(row.narration, str) or not row.narration.strip():
            raise SubtitleStageError("A rendered scene has no narration for subtitles.")
        duration = row.actual_duration
        if (isinstance(duration, bool) or not isinstance(duration, (int, float))
                or not math.isfinite(float(duration)) or duration <= 0):
            raise SubtitleStageError("Persisted scene audio duration is invalid.")
        if "beats" in stored:
            if row.scene_id not in beat_timing:
                raise SubtitleStageError("Measured beat timing is missing for a scene.")
            try:
                _validate_beat_timing(stored, beat_timing[row.scene_id], float(duration))
            except Exception as exc:
                raise SubtitleStageError("Persisted measured beat timing is invalid.") from exc
            scene["beats"] = stored["beats"]
        elif row.scene_id in beat_timing:
            raise SubtitleStageError("Legacy scene has unexpected beat timing metadata.")
        scenes.append(scene)
    return job, plan, rows, scenes


def _assets_for_scene(db: Session, scene_id: str, asset_type: str) -> list[GeneratedAsset]:
    return list(db.scalars(select(GeneratedAsset).where(
        GeneratedAsset.scene_id == scene_id,
        GeneratedAsset.asset_type == asset_type,
    )).all())


def _subtitle_location(
    job: GenerationJob, plan: VideoPlan, scene: VideoScene,
) -> tuple[Path, str]:
    if (job.video_plan_id != plan.video_plan_id or plan.student_id != job.student_id
            or plan.lesson_id != job.lesson_id or scene.video_plan_id != plan.video_plan_id
            or scene.lesson_id != job.lesson_id):
        raise SubtitleStageError("Subtitle ownership does not match the generation job.")
    target = get_scene_file_path(
        job.student_id, job.lesson_id, scene.sequence_number, "srt"
    ).resolve()
    return target, project_relative_path(target)


def _validate_subtitle_asset(
    asset: GeneratedAsset, job: GenerationJob, plan: VideoPlan,
    scene: VideoScene, target: Path, relative: str, duration: float, narration: str,
) -> None:
    if (asset.student_id != job.student_id or asset.lesson_id != job.lesson_id
            or asset.video_plan_id != plan.video_plan_id or asset.scene_id != scene.scene_id
            or asset.asset_type != "SUBTITLE" or asset.file_path != relative):
        raise SubtitleStageError("Persisted subtitle asset ownership or path is invalid.")
    try:
        path = resolve_project_path(asset.file_path)
    except (TypeError, ValueError, OSError) as exc:
        raise SubtitleStageError("Persisted subtitle asset path is invalid.") from exc
    if path != target or not target.is_file() or target.stat().st_size <= 0:
        raise SubtitleStageError("Persisted subtitle file is missing or empty.")
    if asset.file_size != target.stat().st_size:
        raise SubtitleStageError("Subtitle file size does not match its asset record.")
    try:
        content = target.read_text(encoding="utf-8")
        parse_srt(content, duration)
        if content != build_srt(narration, duration):
            raise SubtitleStageError("Persisted subtitles do not match current narration and duration.")
    except (OSError, UnicodeError, SubtitleGenerationError) as exc:
        if isinstance(exc, SubtitleStageError):
            raise
        raise SubtitleStageError("Persisted subtitle file failed validation.") from exc


def _verified_video_inputs(
    db: Session, job: GenerationJob, plan: VideoPlan, rows: list[VideoScene],
    durations: list[float],
) -> None:
    settings = get_settings()
    for scene, duration in zip(rows, durations):
        target, relative = _scene_video_location(job, plan, scene)
        try:
            asset = _find_rendered_asset(db, job, plan, scene, relative)
            if asset is None:
                raise SubtitleStageError("A rendered scene-video asset is missing.")
            _verify_video_asset(
                asset, job, plan, scene, target, relative, duration,
                settings.ffprobe_path, settings.ffmpeg_path,
            )
        except SubtitleStageError:
            raise
        except Exception as exc:
            raise SubtitleStageError("A rendered scene-video asset failed verification.") from exc


def _verified_audio_inputs(
    db: Session, job: GenerationJob, plan: VideoPlan, rows: list[VideoScene],
) -> list[float]:
    try:
        return _verified_audio_durations(db, job, plan, rows)
    except Exception as exc:
        raise SubtitleStageError("A narration audio asset failed verification.") from exc


def _run_stage(db: Session, generation_job_id: str) -> None:
    job, plan, rows, scenes = _load_records(db, generation_job_id)
    db.rollback()
    durations = _verified_audio_inputs(db, job, plan, rows)
    _verified_video_inputs(db, job, plan, rows, durations)
    db.rollback()

    settings = get_settings()
    lock_path = settings.generated_root.resolve() / ".subtitle-locks" / f"{job.generation_job_id}.lock"
    with _job_file_lock(lock_path):
        db.expire_all()
        job, plan, rows, scenes = _load_records(db, generation_job_id)
        db.rollback()
        durations = _verified_audio_inputs(db, job, plan, rows)
        _verified_video_inputs(db, job, plan, rows, durations)
        db.rollback()

        for row, scene, duration in zip(rows, scenes, durations):
            target, relative = _subtitle_location(job, plan, row)
            target.parent.mkdir(parents=True, exist_ok=True)
            assets = _assets_for_scene(db, row.scene_id, "SUBTITLE")
            if len(assets) > 1:
                raise SubtitleStageError("Duplicate subtitle assets exist for a scene.")
            if assets:
                _validate_subtitle_asset(
                    assets[0], job, plan, row, target, relative, duration, scene["narration"],
                )
                db.rollback()
                continue
            db.rollback()
            if target.exists():
                raise SubtitleStageError("An unrecorded subtitle file blocks safe generation.")
            try:
                generated_path = generate_subtitles(
                    row.scene_id, scene["narration"], float(row.actual_duration), relative,
                )
                if generated_path != relative or not target.is_file() or target.stat().st_size <= 0:
                    raise SubtitleStageError("Subtitle generator returned an invalid output.")
                content = target.read_text(encoding="utf-8")
                parse_srt(content, float(row.actual_duration))
                if content != build_srt(scene["narration"], float(row.actual_duration)):
                    raise SubtitleStageError("Generated subtitles do not match narration.")
            except SubtitleStageError:
                raise
            except Exception as exc:
                raise SubtitleStageError("Scene subtitle generation or validation failed.") from exc

            db.expire_all()
            current_job, current_plan, current_rows, current_scenes = _load_records(db, generation_job_id)
            current_row = current_rows[row.sequence_number - 1]
            if (current_job.status != "GENERATING_SUBTITLES"
                    or current_plan.video_plan_id != plan.video_plan_id
                    or current_row.scene_id != row.scene_id or current_row.status != "RENDERED"
                    or _assets_for_scene(db, row.scene_id, "SUBTITLE")):
                raise SubtitleStageError("Subtitle state changed while the file was generated.")
            asset = GeneratedAsset(
                asset_id=generate_asset_id(), student_id=job.student_id,
                lesson_id=job.lesson_id, video_plan_id=plan.video_plan_id,
                scene_id=row.scene_id, asset_type="SUBTITLE", file_path=relative,
                file_size=target.stat().st_size, created_at=datetime.now(timezone.utc),
            )
            try:
                repositories.create_generated_asset(db, asset)
                db.commit()
            except Exception as exc:
                db.rollback()
                # The published file remains an unrecorded orphan for manual recovery.
                raise SubtitleStageError("Subtitle asset metadata could not be persisted safely.") from exc

        db.expire_all()
        job, plan, rows, scenes = _load_records(db, generation_job_id)
        durations = _verified_audio_inputs(db, job, plan, rows)
        _verified_video_inputs(db, job, plan, rows, durations)
        for row, scene, duration in zip(rows, scenes, durations):
            target, relative = _subtitle_location(job, plan, row)
            assets = _assets_for_scene(db, row.scene_id, "SUBTITLE")
            if len(assets) != 1:
                raise SubtitleStageError("Subtitle checkpoint is missing a unique scene asset.")
            _validate_subtitle_asset(
                assets[0], job, plan, row, target, relative, duration, scene["narration"],
            )
        from backend.jobs.generation_job import update_generation_job_status
        update_generation_job_status(db, generation_job_id, "ASSEMBLING", job.progress_percent)
        db.commit()


def generate_or_verify_scene_subtitles(db: Session, generation_job_id: str) -> None:
    """Complete the subtitle checkpoint before handing off to assembly."""
    if not _safe_id(generation_job_id, "JOB"):
        raise SubtitleStageError("Video job identifier is invalid.")
    job = db.get(GenerationJob, generation_job_id)
    if job is None or job.status != "GENERATING_SUBTITLES":
        raise SubtitleStageError("Video job is not at the subtitle stage.")
    _run_stage(db, generation_job_id)
