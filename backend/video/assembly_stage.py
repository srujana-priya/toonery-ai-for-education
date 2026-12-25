"""Persist and safely reuse the synchronized final-video assembly asset."""
from __future__ import annotations

import logging
import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config.settings import get_settings
from backend.database import repositories
from backend.database.models import GeneratedAsset, GenerationJob, VideoPlan, VideoScene
from backend.utils.files import (
    get_final_video_path,
    get_scene_file_path,
    project_relative_path,
    resolve_project_path,
)
from backend.utils.ids import generate_asset_id
from backend.video.audio_stage import _audio_location
from backend.video.ffmpeg_assembler import (
    VideoAssemblyError,
    assemble_video,
    verify_assembled_video,
)
from backend.video.scene_preview import _safe_id
from backend.video.scene_render_stage import (
    _find_rendered_asset,
    _job_file_lock,
    _scene_video_location,
)
from backend.video.synchronization_stage import _load_records


LOGGER = logging.getLogger(__name__)


class AssemblyStageError(RuntimeError):
    """The synchronized scene set could not be assembled and persisted safely."""


def _assets(db: Session, job: GenerationJob) -> list[GeneratedAsset]:
    return list(db.scalars(select(GeneratedAsset).where(
        GeneratedAsset.student_id == job.student_id,
        GeneratedAsset.lesson_id == job.lesson_id,
        GeneratedAsset.asset_type == "FINAL_VIDEO",
        GeneratedAsset.scene_id.is_(None),
    )).all())


def _verify_recorded_file(
    asset: GeneratedAsset, job: GenerationJob, plan: VideoPlan,
    expected_path: Path, expected_relative: str,
) -> None:
    if (asset.asset_type != "FINAL_VIDEO" or asset.scene_id is not None
            or asset.student_id != job.student_id or asset.lesson_id != job.lesson_id
            or asset.video_plan_id != plan.video_plan_id
            or asset.file_path != expected_relative):
        raise AssemblyStageError("Recorded final-video ownership or path is inconsistent.")
    try:
        actual_path = resolve_project_path(asset.file_path)
        size = expected_path.stat().st_size
    except (OSError, TypeError, ValueError) as exc:
        raise AssemblyStageError("Recorded final-video file is unavailable.") from exc
    if (actual_path != expected_path or not expected_path.is_file()
            or size <= 0 or asset.file_size != size):
        raise AssemblyStageError("Recorded final-video metadata does not match its file.")


def _scene_inputs(db: Session, generation_job_id: str) -> tuple[GenerationJob, VideoPlan, list[VideoScene], list[dict]]:
    try:
        job, plan, rows, scenes = _load_records(db, generation_job_id)
    except Exception as exc:
        raise AssemblyStageError("Video job or persisted plan is invalid for assembly.") from exc
    if job.status != "ASSEMBLING" or not rows or any(row.status != "SYNCHRONIZED" for row in rows):
        raise AssemblyStageError("Every scene must pass synchronization before assembly.")

    scene_inputs: list[dict] = []
    for row, scene in zip(rows, scenes):
        try:
            audio_path, audio_relative = _audio_location(job, plan, row)
            video_path, video_relative = _scene_video_location(job, plan, row)
            subtitle_path = get_scene_file_path(
                job.student_id, job.lesson_id, row.sequence_number, "srt",
            ).resolve()
            subtitle_relative = project_relative_path(subtitle_path)
            audio_assets = list(db.scalars(select(GeneratedAsset).where(
                GeneratedAsset.scene_id == row.scene_id,
                GeneratedAsset.asset_type == "AUDIO",
            )).all())
            subtitle_assets = list(db.scalars(select(GeneratedAsset).where(
                GeneratedAsset.scene_id == row.scene_id,
                GeneratedAsset.asset_type == "SUBTITLE",
            )).all())
            if len(audio_assets) != 1 or len(subtitle_assets) != 1:
                raise AssemblyStageError("Each synchronized scene requires one AUDIO and SUBTITLE asset.")
            video_asset = _find_rendered_asset(db, job, plan, row, video_relative)
            if video_asset is None:
                raise AssemblyStageError("A synchronized scene has no rendered VIDEO asset.")
            for asset, kind, path, relative in (
                (audio_assets[0], "AUDIO", audio_path, audio_relative),
                (video_asset, "VIDEO", video_path, video_relative),
                (subtitle_assets[0], "SUBTITLE", subtitle_path, subtitle_relative),
            ):
                if (asset.student_id != job.student_id or asset.lesson_id != job.lesson_id
                        or asset.video_plan_id != plan.video_plan_id
                        or asset.scene_id != row.scene_id or asset.asset_type != kind
                        or asset.file_path != relative):
                    raise AssemblyStageError(f"Persisted {kind} scene ownership is invalid.")
                resolved = resolve_project_path(asset.file_path)
                if (resolved != path or not path.is_file() or path.stat().st_size <= 0
                        or asset.file_size != path.stat().st_size):
                    raise AssemblyStageError(f"Persisted {kind} scene file is invalid.")
            scene_inputs.append({
                "scene_id": row.scene_id,
                "video_path": video_relative,
                "audio_path": audio_relative,
                "subtitle_path": subtitle_relative,
                "actual_duration": float(row.actual_duration),
                "synchronized": True,
            })
        except AssemblyStageError:
            raise
        except Exception as exc:
            raise AssemblyStageError("A synchronized scene asset set is invalid.") from exc
    return job, plan, rows, scene_inputs


def final_video_validation_context(
    db: Session, generation_job_id: str,
) -> tuple[GenerationJob, VideoPlan, list[dict], GeneratedAsset, Path]:
    """Load and verify the recorded final asset and its exact synchronized inputs."""
    job, plan, _rows, scene_inputs = _scene_inputs(db, generation_job_id)
    records = _assets(db, job)
    if len(records) != 1:
        raise AssemblyStageError("Exactly one recorded FINAL_VIDEO asset is required.")
    target = get_final_video_path(job.student_id, job.lesson_id).resolve()
    relative = project_relative_path(target)
    asset = records[0]
    _verify_recorded_file(asset, job, plan, target, relative)
    return job, plan, scene_inputs, asset, target


def _persist_final_asset(
    db: Session, job: GenerationJob, plan: VideoPlan, target: Path, relative: str,
) -> None:
    asset = GeneratedAsset(
        asset_id=generate_asset_id(), student_id=job.student_id,
        lesson_id=job.lesson_id, video_plan_id=plan.video_plan_id,
        scene_id=None, asset_type="FINAL_VIDEO", file_path=relative,
        file_size=target.stat().st_size, created_at=datetime.now(timezone.utc),
    )
    try:
        repositories.create_generated_asset(db, asset)
        db.commit()
    except Exception as exc:
        db.rollback()
        # The published final file is retained. A later attempt will identify it
        # as an unrecorded output and require manual recovery.
        raise AssemblyStageError("Final-video metadata could not be persisted safely.") from exc
    db.expire_all()
    saved = db.get(GeneratedAsset, asset.asset_id)
    if (saved is None or saved.file_path != relative or saved.file_size != target.stat().st_size
            or saved.video_plan_id != plan.video_plan_id or saved.asset_type != "FINAL_VIDEO"):
        raise AssemblyStageError("Persisted final-video asset could not be verified.")


def _assemble_or_reuse(db: Session, generation_job_id: str) -> None:
    job, plan, rows, scene_inputs = _scene_inputs(db, generation_job_id)
    db.rollback()
    target = get_final_video_path(job.student_id, job.lesson_id).resolve()
    relative = project_relative_path(target)
    records = _assets(db, job)
    if len(records) > 1:
        raise AssemblyStageError("Duplicate FINAL_VIDEO asset records make recovery ambiguous.")
    if records:
        asset = records[0]
        if asset.video_plan_id != plan.video_plan_id:
            raise AssemblyStageError("The lesson's final-video path belongs to another plan.")
        _verify_recorded_file(asset, job, plan, target, relative)
        try:
            verify_assembled_video(str(target), scene_inputs)
        except VideoAssemblyError as exc:
            raise AssemblyStageError("The recorded final video failed re-verification.") from exc
        db.rollback()
        return
    if target.exists():
        raise AssemblyStageError("An unrecorded final-video file blocks safe assembly.")

    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        staging_dir = Path(tempfile.mkdtemp(
            prefix=f".wh-final-video-{job.generation_job_id}-", dir=target.parent,
        ))
    except OSError as exc:
        raise AssemblyStageError("Final-video staging could not be created.") from exc
    staged_output = staging_dir / "final_video.mp4"
    published = False
    try:
        try:
            assembled = assemble_video(scene_inputs, str(staged_output))
        except VideoAssemblyError as exc:
            raise AssemblyStageError("Final MP4 assembly failed.") from exc
        if Path(assembled).resolve() != staged_output.resolve() or not staged_output.is_file() or staged_output.stat().st_size <= 0:
            raise AssemblyStageError("Assembler did not produce its expected non-empty output.")
        # Windows MoveFile/rename is same-volume atomic and fails if the target
        # exists. On other local filesystems, an exclusive hard link provides
        # the same no-replace publication behavior.
        try:
            if os.name == "nt":
                os.rename(staged_output, target)
            else:
                os.link(staged_output, target)
                staged_output.unlink()
        except FileExistsError as exc:
            raise AssemblyStageError("A final-video file appeared during assembly; it was preserved.") from exc
        except OSError as exc:
            raise AssemblyStageError("Final-video output could not be published without overwrite.") from exc
        published = True
        db.expire_all()
        current_job, current_plan, current_rows, _ = _scene_inputs(db, generation_job_id)
        if (current_job.status != "ASSEMBLING" or current_plan.video_plan_id != plan.video_plan_id
                or [row.scene_id for row in current_rows] != [row.scene_id for row in rows]
                or any(row.status != "SYNCHRONIZED" for row in current_rows)
                or _assets(db, current_job)):
            raise AssemblyStageError("Assembly ownership changed before final-asset persistence.")
        _persist_final_asset(db, current_job, current_plan, target, relative)
    except Exception:
        db.rollback()
        # Never remove a published video after persistence may have committed;
        # unrecorded files are deliberately retained for manual recovery.
        try:
            shutil.rmtree(staging_dir)
        except OSError as cleanup_error:
            LOGGER.error("Final-video staging cleanup failed (error_type=%s, stage=%s, published=%s).",
                         type(cleanup_error).__name__, staging_dir.name, published)
        raise
    try:
        shutil.rmtree(staging_dir)
    except OSError as cleanup_error:
        LOGGER.error("Final-video staging cleanup failed after persistence (error_type=%s, stage=%s).",
                     type(cleanup_error).__name__, staging_dir.name)


def assemble_or_verify_video_job(db: Session, generation_job_id: str) -> None:
    """Assemble or safely reuse this job's FINAL_VIDEO while status stays ASSEMBLING."""
    if not _safe_id(generation_job_id, "JOB"):
        raise AssemblyStageError("Video job identifier is invalid.")
    job = db.get(GenerationJob, generation_job_id)
    if job is None or job.status != "ASSEMBLING":
        raise AssemblyStageError("Video job is not at the assembly stage.")
    lock_root = get_settings().generated_root.resolve() / ".assembly-locks"
    lock_path = lock_root / f"{job.student_id}_{job.lesson_id}.lock"
    try:
        with _job_file_lock(lock_path):
            db.expire_all()
            _assemble_or_reuse(db, generation_job_id)
    except AssemblyStageError:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        raise AssemblyStageError("Final video assembly could not be completed safely.") from exc
