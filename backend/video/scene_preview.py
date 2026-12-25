"""Persist and verify silent, provisional previews for a validated video plan."""
from __future__ import annotations

import json
import errno
import math
import os
import subprocess
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path
from typing import Any, Iterator

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config.settings import get_settings
from backend.database import repositories
from backend.database.models import GeneratedAsset, GenerationJob, VideoPlan, VideoScene
from backend.utils.files import get_lesson_directory, project_relative_path, resolve_project_path
from backend.utils.ids import generate_asset_id
from backend.video.render_profiles import persisted_plan_envelope_valid, render_selection_from_plan
from backend.video.scene_renderer import (
    SceneRenderError,
    _outgoing_state_for_scene,
    _validate_scene_renderability,
    render_scene,
)
_PLAN_FIELDS = {"video_plan_id", "lesson_id", "student_id", "title", "scenes", "status"}
_SCENE_FIELDS = {
    "scene_id", "sequence_number", "purpose", "narration", "visuals",
    "target_duration", "transitions", "emphasis",
}


class ScenePreviewError(RuntimeError):
    """A persisted plan could not produce a complete, verified preview checkpoint."""


class FileLockTimeout(TimeoutError):
    """A bounded local file-lock acquisition ended while another owner held it."""


class _ProbeUnavailable(ScenePreviewError):
    pass


def _safe_id(value: Any, prefix: str) -> bool:
    return (isinstance(value, str) and len(value) == 10
            and value.startswith(prefix + "_") and value[4:].isdigit())


@contextmanager
def _job_file_lock(path: Path, *, timeout_seconds: float | None = None) -> Iterator[None]:
    """Serialize local stage calls; optionally bound how long a contender waits.

    Existing stage callers retain their platform-default blocking behavior.
    Worker dispatch supplies a finite timeout and treats contention as a safe
    duplicate-dispatch no-op.
    """
    if timeout_seconds is not None and timeout_seconds < 0:
        raise ValueError("timeout_seconds must be non-negative")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as lock_file:
        lock_file.seek(0, os.SEEK_END)
        if lock_file.tell() == 0:
            lock_file.write(b"\0")
            lock_file.flush()
        lock_file.seek(0)
        deadline = (
            None if timeout_seconds is None
            else time.monotonic() + timeout_seconds
        )
        acquired = False
        if os.name == "nt":
            import msvcrt

            mode = msvcrt.LK_LOCK if deadline is None else msvcrt.LK_NBLCK
            while True:
                lock_file.seek(0)
                try:
                    msvcrt.locking(lock_file.fileno(), mode, 1)
                    acquired = True
                    break
                except OSError as exc:
                    if deadline is None or exc.errno not in {
                        errno.EACCES, errno.EAGAIN,
                        getattr(errno, "EDEADLK", errno.EACCES),
                        getattr(errno, "EDEADLOCK", errno.EACCES),
                    }:
                        raise
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise FileLockTimeout("Timed out waiting for a local file lock.") from exc
                    time.sleep(min(0.1, remaining))
        else:
            import fcntl

            if deadline is None:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
                acquired = True
            else:
                while True:
                    try:
                        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                        acquired = True
                        break
                    except OSError as exc:
                        if exc.errno not in {errno.EACCES, errno.EAGAIN}:
                            raise
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise FileLockTimeout("Timed out waiting for a local file lock.") from exc
                        time.sleep(min(0.1, remaining))
        try:
            yield
        finally:
            if acquired:
                if os.name == "nt":
                    lock_file.seek(0)
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def _preview_location(job: GenerationJob, plan: VideoPlan, scene: VideoScene) -> tuple[Path, str]:
    base = get_lesson_directory(job.student_id, job.lesson_id)
    directory = base / "previews" / plan.video_plan_id / "scenes" / f"scene_{scene.sequence_number:06d}"
    target = (directory / f"scene_{scene.sequence_number:06d}.mp4").resolve()
    # Reuse the generated-root containment check and the canonical project-relative
    # asset path rule. A custom generated root outside the project is unsupported.
    target.relative_to(base)
    return target, project_relative_path(target)


def _scene_from_row(row: VideoScene) -> dict[str, Any]:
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
        raise ScenePreviewError("persisted scene JSON is invalid") from exc
    return scene


def _load_validated_records(db: Session, job_id: str) -> tuple[GenerationJob, VideoPlan, list[VideoScene], list[dict[str, Any]]]:
    job = db.get(GenerationJob, job_id)
    if job is None or job.job_type != "VIDEO" or not _safe_id(job.generation_job_id, "JOB"):
        raise ScenePreviewError("video job is unavailable")
    if not _safe_id(job.student_id, "STU") or not _safe_id(job.lesson_id, "LES"):
        raise ScenePreviewError("video job identity is invalid")
    if not _safe_id(job.video_plan_id, "VPL"):
        raise ScenePreviewError("video job has no persisted plan")

    plan = db.get(VideoPlan, job.video_plan_id)
    if (plan is None or plan.video_plan_id != job.video_plan_id
            or plan.student_id != job.student_id or plan.lesson_id != job.lesson_id
            or plan.status != "VALIDATED"):
        raise ScenePreviewError("video plan association is invalid")
    try:
        plan_data = json.loads(plan.plan_json)
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise ScenePreviewError("persisted video plan JSON is invalid") from exc
    if (not persisted_plan_envelope_valid(plan_data, allow_beat_timing=False)
            or plan_data.get("video_plan_id") != plan.video_plan_id
            or plan_data.get("student_id") != job.student_id
            or plan_data.get("lesson_id") != job.lesson_id
            or plan_data.get("status") != "VALIDATED"
            or not isinstance(plan_data.get("title"), str)
            or not plan_data["title"].strip()
            or not isinstance(plan_data.get("input_snapshot"), dict)
            or not isinstance(plan_data.get("scenes"), list)
            or not plan_data["scenes"]):
        raise ScenePreviewError("persisted video plan envelope is inconsistent")

    rows = repositories.get_video_scenes(db, plan.video_plan_id)
    planned_scenes = plan_data["scenes"]
    if len(rows) != len(planned_scenes):
        raise ScenePreviewError("persisted plan and scene rows do not match")
    scenes: list[dict[str, Any]] = []
    for index, (row, stored) in enumerate(zip(rows, planned_scenes), start=1):
        if (row.video_plan_id != plan.video_plan_id or row.lesson_id != job.lesson_id
                or row.sequence_number != index or row.status != "VALIDATED"
                or not _safe_id(row.scene_id, "SCN")
                or not isinstance(stored, dict)
                or set(stored) not in (_SCENE_FIELDS, _SCENE_FIELDS | {"beats"})
                or stored.get("scene_id") != row.scene_id
                or stored.get("sequence_number") != index):
            raise ScenePreviewError("persisted scene association or order is invalid")
        scene = _scene_from_row(row)
        if {key: stored[key] for key in _SCENE_FIELDS} != scene:
            raise ScenePreviewError("persisted plan and scene content do not match")
        if "beats" in stored:
            scene["beats"] = stored["beats"]
        scenes.append(scene)
    return job, plan, rows, scenes


def _probe_preview(path: Path, expected_duration: float, ffprobe_path: str) -> None:
    if not path.is_file() or path.stat().st_size <= 0:
        raise ScenePreviewError("preview file is missing or empty")
    command = [
        ffprobe_path, "-v", "error", "-show_entries",
        "format=duration:stream=codec_type,avg_frame_rate", "-of", "json", str(path),
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        raise _ProbeUnavailable("preview media probe is unavailable") from exc
    if result.returncode != 0:
        raise ScenePreviewError("preview media probe rejected the file")
    try:
        payload = json.loads(result.stdout)
        streams = payload["streams"]
        video = [item for item in streams if item.get("codec_type") == "video"]
        audio = [item for item in streams if item.get("codec_type") == "audio"]
        duration = float(payload["format"]["duration"])
        frame_rate = Fraction(video[0]["avg_frame_rate"])
    except (KeyError, TypeError, ValueError, ZeroDivisionError, IndexError, json.JSONDecodeError) as exc:
        raise ScenePreviewError("preview media metadata is invalid") from exc
    if (not video or audio or not math.isfinite(duration) or duration <= 0
            or frame_rate <= 0 or not math.isfinite(expected_duration)
            or expected_duration <= 0
            or abs(duration - expected_duration) > float(1 / frame_rate) + 0.001):
        raise ScenePreviewError("preview media streams or duration are invalid")


def _asset_for_scene(
    db: Session, *, student_id: str, lesson_id: str,
    plan_id: str, scene_id: str, expected_relative_path: str,
) -> GeneratedAsset | None:
    candidates = list(db.scalars(select(GeneratedAsset).where(
        GeneratedAsset.video_plan_id == plan_id,
        GeneratedAsset.scene_id == scene_id,
        GeneratedAsset.asset_type == "VIDEO",
    )).all())
    matches = [asset for asset in candidates if asset.file_path == expected_relative_path]
    if len(matches) > 1:
        raise ScenePreviewError("duplicate preview assets exist for a scene")
    if matches and (matches[0].student_id != student_id or matches[0].lesson_id != lesson_id):
        raise ScenePreviewError("video asset association does not match the preview contract")
    return matches[0] if matches else None


def _verify_asset(asset: GeneratedAsset, path: Path, expected_duration: float, ffprobe_path: str) -> None:
    try:
        actual = resolve_project_path(asset.file_path)
    except (TypeError, ValueError, OSError) as exc:
        raise ScenePreviewError("preview asset path is invalid") from exc
    if actual != path or asset.file_size != path.stat().st_size:
        raise ScenePreviewError("preview asset metadata does not match its file")
    _probe_preview(path, expected_duration, ffprobe_path)


def _persist_asset(
    db: Session, job: GenerationJob, plan: VideoPlan, row: VideoScene,
    target: Path, relative_path: str,
) -> GeneratedAsset:
    asset = GeneratedAsset(
        asset_id=generate_asset_id(),
        student_id=job.student_id,
        lesson_id=job.lesson_id,
        video_plan_id=plan.video_plan_id,
        scene_id=row.scene_id,
        asset_type="VIDEO",
        file_path=relative_path,
        file_size=target.stat().st_size,
        created_at=datetime.now(timezone.utc),
    )
    repositories.create_generated_asset(db, asset)
    db.commit()
    return asset


def _run_preview_stage(db: Session, generation_job_id: str) -> None:
    job, plan, rows, scenes = _load_validated_records(db, generation_job_id)
    try:
        visual_style, pacing_preset = render_selection_from_plan(json.loads(plan.plan_json))
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise ScenePreviewError("persisted plan rendering selection is invalid") from exc
    from backend.jobs.generation_job import update_generation_job_status
    if job.status not in {"RENDERING_SCENE_PREVIEWS", "SCENES_RENDERED"}:
        raise ScenePreviewError("video job is not at the preview checkpoint")

    db.rollback()  # Do not hold a SQLite read/write transaction during rendering or probing.
    # Validate the whole ordered plan and renderer subset before publishing its first file.
    state: dict[str, dict] = {}
    for scene in scenes:
        try:
            _validate_scene_renderability(scene, state, visual_style)
        except SceneRenderError:
            raise ScenePreviewError("scene contains unsupported or unrenderable visual data") from None
        state = _outgoing_state_for_scene(scene, state)

    settings = get_settings()
    lock_path = settings.generated_root.resolve() / ".preview-locks" / f"{job.generation_job_id}.lock"
    with _job_file_lock(lock_path):
        # Another invocation may have completed while this one waited.
        db.expire_all()
        job, plan, rows, scenes = _load_validated_records(db, generation_job_id)
        try:
            visual_style, pacing_preset = render_selection_from_plan(json.loads(plan.plan_json))
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ScenePreviewError("persisted plan rendering selection is invalid") from exc
        db.rollback()
        settings = get_settings()
        if job.status == "SCENES_RENDERED":
            for row, scene in zip(rows, scenes):
                target, relative = _preview_location(job, plan, row)
                asset = _asset_for_scene(
                    db, student_id=job.student_id, lesson_id=job.lesson_id,
                    plan_id=plan.video_plan_id, scene_id=row.scene_id,
                    expected_relative_path=relative,
                )
                if asset is None:
                    raise ScenePreviewError("completed preview checkpoint is missing an asset")
                _verify_asset(asset, target, float(scene["target_duration"]), settings.ffprobe_path)
            return

        if job.status != "RENDERING_SCENE_PREVIEWS":
            raise ScenePreviewError("video job changed before preview rendering")

        # Reconstruct transient CARRY state in order. Existing verified assets are
        # never overwritten; the state helper replays only declarative operations.
        state = {}
        for row, scene in zip(rows, scenes):
            target, relative = _preview_location(job, plan, row)
            asset = _asset_for_scene(
                db, student_id=job.student_id, lesson_id=job.lesson_id,
                plan_id=plan.video_plan_id, scene_id=row.scene_id,
                expected_relative_path=relative,
            )
            if asset is not None:
                _verify_asset(asset, target, float(scene["target_duration"]), settings.ffprobe_path)
                state = _outgoing_state_for_scene(scene, state)
                continue

            # End the asset lookup's read transaction before probing or rendering.
            db.rollback()
            if target.exists():
                # A path and a valid MP4 do not prove which process produced
                # an unrecorded file. Preserve it and fail without adoption or
                # overwrite; a separate recovery policy would be needed to
                # establish provenance safely.
                raise ScenePreviewError("unrecorded preview file blocks safe rendering")

            output, state = render_scene(
                scene, str(target), float(scene["target_duration"]),
                initial_visual_state=state,
                visual_style=visual_style,
                pacing_preset=pacing_preset,
            )
            published = Path(output).resolve()
            if published != target:
                raise ScenePreviewError("renderer published to an unexpected path")
            _probe_preview(target, float(scene["target_duration"]), settings.ffprobe_path)

            db.expire_all()
            job, plan, rows, _ = _load_validated_records(db, generation_job_id)
            db.rollback()
            row = rows[scene["sequence_number"] - 1]
            _persist_asset(db, job, plan, row, target, relative)
            db.rollback()

        db.expire_all()
        job, plan, rows, scenes = _load_validated_records(db, generation_job_id)
        for row, scene in zip(rows, scenes):
            target, relative = _preview_location(job, plan, row)
            asset = _asset_for_scene(
                db, student_id=job.student_id, lesson_id=job.lesson_id,
                plan_id=plan.video_plan_id, scene_id=row.scene_id,
                expected_relative_path=relative,
            )
            if asset is None:
                raise ScenePreviewError("preview stage ended without every asset")
            _verify_asset(asset, target, float(scene["target_duration"]), settings.ffprobe_path)
        update_generation_job_status(
            db, job.generation_job_id, "SCENES_RENDERED", job.progress_percent
        )
        db.commit()


def render_or_verify_scene_previews(db: Session, generation_job_id: str) -> None:
    """Render/recover previews or re-verify the resumable SCENES_RENDERED checkpoint."""
    if not _safe_id(generation_job_id, "JOB"):
        raise ScenePreviewError("video job identifier is invalid")
    job = db.get(GenerationJob, generation_job_id)
    if job is None:
        raise ScenePreviewError("video job is unavailable")
    _run_preview_stage(db, generation_job_id)
