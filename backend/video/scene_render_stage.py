"""Render, persist, and verify audio-duration scene video assets."""
from __future__ import annotations

import json
import math
import os
import subprocess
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
from backend.utils.files import (
    get_scene_file_path,
    project_relative_path,
    resolve_project_path,
)
from backend.utils.ids import generate_asset_id
from backend.video.audio_stage import (
    AUDIO_DURATION_TOLERANCE_SECONDS,
    _audio_location,
    _validate_beat_timing,
)
from backend.video.scene_preview import _preview_location, _safe_id
from backend.video.scene_renderer import (
    SceneRenderError,
    _outgoing_state_for_scene,
    _validate_scene_renderability,
    render_scene,
)
from backend.video.scene_validator import SceneValidationError
from backend.video.tts_engine import probe_audio_duration
from backend.video.render_profiles import persisted_plan_envelope_valid, render_selection_from_plan


_PLAN_FIELDS = {"video_plan_id", "lesson_id", "student_id", "title", "scenes", "status"}
_SCENE_FIELDS = {
    "scene_id", "sequence_number", "purpose", "narration", "visuals",
    "target_duration", "transitions", "emphasis",
}


class SceneRenderStageError(RuntimeError):
    """The audio-duration scene-render checkpoint could not be completed."""


@contextmanager
def _job_file_lock(path: Path) -> Iterator[None]:
    """Serialize same-job rendering/resume calls across local processes."""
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


def _scene_video_location(
    job: GenerationJob, plan: VideoPlan, scene: VideoScene,
) -> tuple[Path, str]:
    if not (job.video_plan_id == plan.video_plan_id
            and plan.student_id == job.student_id and plan.lesson_id == job.lesson_id
            and scene.video_plan_id == plan.video_plan_id
            and scene.lesson_id == job.lesson_id):
        raise SceneRenderStageError("Scene video ownership does not match the job.")
    target = get_scene_file_path(
        job.student_id, job.lesson_id, scene.sequence_number, "mp4"
    ).resolve()
    return target, project_relative_path(target)


def _scene_from_row(row: VideoScene) -> dict[str, Any]:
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
        raise SceneRenderStageError("Persisted scene JSON is invalid.") from exc


def _load_records(db: Session, generation_job_id: str):
    job = db.get(GenerationJob, generation_job_id)
    if (job is None or job.job_type != "VIDEO" or job.status != "RENDERING_SCENES"
            or not _safe_id(job.generation_job_id, "JOB")
            or not _safe_id(job.student_id, "STU")
            or not _safe_id(job.lesson_id, "LES")
            or not _safe_id(job.video_plan_id, "VPL")):
        raise SceneRenderStageError("Video job is unavailable or outside scene rendering.")
    plan = db.get(VideoPlan, job.video_plan_id)
    if (plan is None or plan.student_id != job.student_id or plan.lesson_id != job.lesson_id
            or plan.status != "VALIDATED"):
        raise SceneRenderStageError("Persisted video-plan ownership is invalid.")
    try:
        payload = json.loads(plan.plan_json)
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise SceneRenderStageError("Persisted video-plan JSON is invalid.") from exc
    if (not persisted_plan_envelope_valid(payload, allow_beat_timing=True)
            or payload.get("video_plan_id") != plan.video_plan_id
            or payload.get("student_id") != job.student_id
            or payload.get("lesson_id") != job.lesson_id
            or payload.get("status") != "VALIDATED"
            or not isinstance(payload.get("title"), str)
            or not payload["title"].strip()
            or not isinstance(payload.get("input_snapshot"), dict)
            or not isinstance(payload.get("scenes"), list)
            or not payload["scenes"]):
        raise SceneRenderStageError("Persisted video-plan metadata is inconsistent.")

    rows = repositories.get_video_scenes(db, plan.video_plan_id)
    planned = payload["scenes"]
    beat_timing = payload.get("beat_timing", {})
    if (not isinstance(beat_timing, dict)
            or not {row.scene_id for row in rows}.issuperset(beat_timing)):
        raise SceneRenderStageError("Persisted beat timing ownership is invalid.")
    if len(rows) != len(planned):
        raise SceneRenderStageError("Persisted plan and scene records do not match.")
    scenes = []
    for index, (row, stored) in enumerate(zip(rows, planned), start=1):
        if (row.video_plan_id != plan.video_plan_id or row.lesson_id != job.lesson_id
                or row.sequence_number != index or row.status not in {"AUDIO_GENERATED", "RENDERED"}
                or not _safe_id(row.scene_id, "SCN")
                or not isinstance(stored, dict)
                or set(stored) not in (_SCENE_FIELDS, _SCENE_FIELDS | {"beats"})
                or stored.get("scene_id") != row.scene_id
                or stored.get("sequence_number") != index):
            raise SceneRenderStageError("Persisted scene association or order is invalid.")
        scene = _scene_from_row(row)
        if {key: stored[key] for key in _SCENE_FIELDS} != scene:
            raise SceneRenderStageError("Persisted plan and scene content do not match.")
        if "beats" in stored:
            if row.scene_id not in beat_timing or not isinstance(row.actual_duration, (int, float)):
                raise SceneRenderStageError("Measured beat timing is missing for an audio scene.")
            try:
                _validate_beat_timing(stored, beat_timing[row.scene_id], float(row.actual_duration))
            except Exception as exc:
                raise SceneRenderStageError("Persisted measured beat timing is invalid.") from exc
            scene["beats"] = stored["beats"]
        elif row.scene_id in beat_timing:
            raise SceneRenderStageError("Legacy scene has unexpected beat timing metadata.")
        scenes.append(scene)
    return job, plan, rows, scenes, beat_timing


def _assets_for_scene(db: Session, scene_id: str, asset_type: str):
    return list(db.scalars(select(GeneratedAsset).where(
        GeneratedAsset.scene_id == scene_id,
        GeneratedAsset.asset_type == asset_type,
    )).all())


def _verified_audio_durations(
    db: Session, job: GenerationJob, plan: VideoPlan, rows: list[VideoScene],
) -> list[float]:
    durations = []
    for scene in rows:
        target, relative = _audio_location(job, plan, scene)
        assets = _assets_for_scene(db, scene.scene_id, "AUDIO")
        if len(assets) != 1:
            raise SceneRenderStageError("Expected exactly one recorded audio asset per scene.")
        asset = assets[0]
        if (asset.student_id != job.student_id or asset.lesson_id != job.lesson_id
                or asset.video_plan_id != plan.video_plan_id or asset.scene_id != scene.scene_id
                or asset.file_path != relative or scene.status not in {"AUDIO_GENERATED", "RENDERED"}):
            raise SceneRenderStageError("Persisted audio asset ownership or scene state is invalid.")
        try:
            recorded_path = resolve_project_path(asset.file_path)
        except (TypeError, ValueError, OSError) as exc:
            raise SceneRenderStageError("Persisted audio asset path is invalid.") from exc
        if (recorded_path != target or not target.is_file() or target.stat().st_size <= 0
                or asset.file_size != target.stat().st_size):
            raise SceneRenderStageError("Persisted audio file is missing or inconsistent.")
        stored = scene.actual_duration
        if (isinstance(stored, bool) or not isinstance(stored, (int, float))
                or not math.isfinite(float(stored)) or stored <= 0):
            raise SceneRenderStageError("Persisted audio duration is invalid.")
        try:
            measured = probe_audio_duration(target)
        except Exception as exc:
            raise SceneRenderStageError("Persisted narration WAV could not be validated.") from exc
        if abs(measured - float(stored)) > AUDIO_DURATION_TOLERANCE_SECONDS:
            raise SceneRenderStageError("Measured and persisted audio durations disagree.")
        # The persisted scene duration is the rendering target. The fresh media
        # probe verifies that persisted value before it is trusted.
        durations.append(float(stored))
    return durations


def _video_location_for_asset(
    asset: GeneratedAsset, job: GenerationJob, plan: VideoPlan,
    scene: VideoScene, expected_path: str,
) -> None:
    if (asset.student_id != job.student_id or asset.lesson_id != job.lesson_id
            or asset.video_plan_id != plan.video_plan_id or asset.scene_id != scene.scene_id
            or asset.file_path != expected_path):
        raise SceneRenderStageError("Persisted scene video ownership or path is invalid.")


def _probe_scene_video(
    path: Path, expected_duration: float, ffprobe_path: str, ffmpeg_path: str,
) -> None:
    if not path.is_file() or path.stat().st_size <= 0:
        raise SceneRenderStageError("Rendered scene video is missing or empty.")
    command = [
        ffprobe_path, "-v", "error", "-show_entries",
        "format=duration:stream=codec_type,avg_frame_rate", "-of", "json", str(path),
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        raise SceneRenderStageError("Scene video media probe is unavailable.") from exc
    if result.returncode != 0:
        raise SceneRenderStageError("Scene video media probe rejected the output.")
    try:
        payload = json.loads(result.stdout)
        streams = payload["streams"]
        videos = [item for item in streams if item.get("codec_type") == "video"]
        audios = [item for item in streams if item.get("codec_type") == "audio"]
        measured = float(payload["format"]["duration"])
        frame_rate = Fraction(videos[0]["avg_frame_rate"])
    except (KeyError, TypeError, ValueError, ZeroDivisionError, IndexError, json.JSONDecodeError) as exc:
        raise SceneRenderStageError("Scene video media metadata is invalid.") from exc
    if (len(videos) != 1 or audios or not math.isfinite(measured) or measured <= 0
            or frame_rate <= 0 or not math.isfinite(expected_duration) or expected_duration <= 0
            or abs(measured - expected_duration) > float(1 / frame_rate) + 0.001):
        raise SceneRenderStageError("Scene video streams or duration are invalid.")
    try:
        decoded = subprocess.run(
            [ffmpeg_path, "-v", "error", "-i", str(path), "-f", "null", "-"],
            capture_output=True, text=True, timeout=120, check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise SceneRenderStageError("Scene video decode validation is unavailable.") from exc
    if decoded.returncode != 0:
        raise SceneRenderStageError("Scene video could not be fully decoded.")


def _verify_video_asset(
    asset: GeneratedAsset, job: GenerationJob, plan: VideoPlan, scene: VideoScene,
    target: Path, relative: str, duration: float, ffprobe_path: str, ffmpeg_path: str,
) -> None:
    _video_location_for_asset(asset, job, plan, scene, relative)
    try:
        path = resolve_project_path(asset.file_path)
    except (TypeError, ValueError, OSError) as exc:
        raise SceneRenderStageError("Persisted scene video path is invalid.") from exc
    if path != target or not target.is_file() or target.stat().st_size <= 0 \
            or asset.file_size != target.stat().st_size:
        raise SceneRenderStageError("Persisted scene video metadata does not match its file.")
    _probe_scene_video(target, duration, ffprobe_path, ffmpeg_path)


def _find_rendered_asset(
    db: Session, job: GenerationJob, plan: VideoPlan, scene: VideoScene,
    relative: str,
) -> GeneratedAsset | None:
    assets = _assets_for_scene(db, scene.scene_id, "VIDEO")
    matches = [asset for asset in assets if asset.file_path == relative]
    if len(matches) > 1:
        raise SceneRenderStageError("Duplicate rendered scene-video assets exist.")
    for asset in assets:
        if asset.file_path != relative:
            # A plan may also have its separately recorded silent preview.
            _preview_path, preview_relative = _preview_location(job, plan, scene)
            if asset.file_path != preview_relative:
                raise SceneRenderStageError("Unexpected VIDEO asset path exists for this scene.")
            if (asset.student_id != job.student_id or asset.lesson_id != job.lesson_id
                    or asset.video_plan_id != plan.video_plan_id or asset.scene_id != scene.scene_id):
                raise SceneRenderStageError("Preview VIDEO asset ownership is invalid.")
    if matches:
        _video_location_for_asset(matches[0], job, plan, scene, relative)
    return matches[0] if matches else None


def _persist_video_asset(
    db: Session, job: GenerationJob, plan: VideoPlan, scene: VideoScene,
    target: Path, relative: str,
) -> None:
    scene.status = "RENDERED"
    scene.updated_at = datetime.now(timezone.utc)
    asset = GeneratedAsset(
        asset_id=generate_asset_id(), student_id=job.student_id, lesson_id=job.lesson_id,
        video_plan_id=plan.video_plan_id, scene_id=scene.scene_id, asset_type="VIDEO",
        file_path=relative, file_size=target.stat().st_size, created_at=datetime.now(timezone.utc),
    )
    try:
        repositories.create_generated_asset(db, asset)
        repositories.update_video_scene(db, scene)
        db.commit()
    except Exception as exc:
        db.rollback()
        # The already-published file is retained as an unrecorded orphan.
        raise SceneRenderStageError("Scene video metadata could not be persisted safely.") from exc


def _run_stage(db: Session, generation_job_id: str) -> None:
    job, plan, rows, scenes, beat_timing = _load_records(db, generation_job_id)
    try:
        visual_style, pacing_preset = render_selection_from_plan(json.loads(plan.plan_json))
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise SceneRenderStageError("Persisted plan rendering selection is invalid.") from exc
    db.rollback()
    audio_durations = _verified_audio_durations(db, job, plan, rows)
    db.rollback()

    settings = get_settings()
    lock_path = settings.generated_root.resolve() / ".scene-render-locks" / f"{job.generation_job_id}.lock"
    with _job_file_lock(lock_path):
        db.expire_all()
        job, plan, rows, scenes, beat_timing = _load_records(db, generation_job_id)
        try:
            visual_style, pacing_preset = render_selection_from_plan(json.loads(plan.plan_json))
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise SceneRenderStageError("Persisted plan rendering selection is invalid.") from exc
        db.rollback()
        audio_durations = _verified_audio_durations(db, job, plan, rows)
        db.rollback()

        # Validate this freshly loaded ordered plan before publishing a clip.
        state: dict[str, dict] = {}
        outgoing_states = []
        try:
            for scene in scenes:
                _validate_scene_renderability(scene, state, visual_style)
                state = _outgoing_state_for_scene(scene, state)
                outgoing_states.append(state)
        except (SceneRenderError, SceneValidationError) as exc:
            raise SceneRenderStageError("Scene plan contains unsupported visual data.") from exc

        state = {}
        for index, (scene_row, scene, duration) in enumerate(zip(rows, scenes, audio_durations)):
            target, relative = _scene_video_location(job, plan, scene_row)
            target.parent.mkdir(parents=True, exist_ok=True)
            asset = _find_rendered_asset(db, job, plan, scene_row, relative)
            expected_state = outgoing_states[index]
            if asset is not None:
                if scene_row.status != "RENDERED":
                    raise SceneRenderStageError("Rendered video asset and scene status disagree.")
                _verify_video_asset(
                    asset, job, plan, scene_row, target, relative, duration,
                    settings.ffprobe_path, settings.ffmpeg_path,
                )
                state = expected_state
                db.rollback()
                continue
            if scene_row.status != "AUDIO_GENERATED":
                raise SceneRenderStageError("Scene status has no matching rendered video asset.")
            db.rollback()
            if target.exists():
                raise SceneRenderStageError("Unrecorded scene video blocks safe rendering.")

            try:
                render_kwargs = {
                    "initial_visual_state": state,
                    "visual_style": visual_style,
                    "pacing_preset": pacing_preset,
                }
                if scene_row.scene_id in beat_timing:
                    render_kwargs["beat_timing"] = beat_timing[scene_row.scene_id]
                rendered_path, rendered_state = render_scene(
                    scene, str(target), duration, **render_kwargs,
                )
            except Exception as exc:
                raise SceneRenderStageError("Audio-duration scene rendering failed.") from exc
            if Path(rendered_path).resolve() != target or rendered_state != expected_state:
                raise SceneRenderStageError("Renderer returned an inconsistent scene result.")
            _probe_scene_video(target, duration, settings.ffprobe_path, settings.ffmpeg_path)

            db.expire_all()
            current_job, current_plan, current_rows, current_scenes, _ = _load_records(db, generation_job_id)
            current_scene = current_rows[index]
            if (current_plan.video_plan_id != plan.video_plan_id
                    or current_job.status != "RENDERING_SCENES"
                    or current_scene.scene_id != scene_row.scene_id
                    or current_scene.status != "AUDIO_GENERATED"
                    or _find_rendered_asset(db, current_job, current_plan, current_scene, relative) is not None):
                raise SceneRenderStageError("Scene video state changed while the scene was rendering.")
            _persist_video_asset(db, current_job, current_plan, current_scene, target, relative)
            state = expected_state
            db.rollback()

        db.expire_all()
        job, plan, rows, scenes, beat_timing = _load_records(db, generation_job_id)
        audio_durations = _verified_audio_durations(db, job, plan, rows)
        for scene_row, duration in zip(rows, audio_durations):
            if scene_row.status != "RENDERED":
                raise SceneRenderStageError("Scene-render stage ended with an incomplete scene.")
            target, relative = _scene_video_location(job, plan, scene_row)
            asset = _find_rendered_asset(db, job, plan, scene_row, relative)
            if asset is None:
                raise SceneRenderStageError("Scene-render stage ended without every video asset.")
            _verify_video_asset(
                asset, job, plan, scene_row, target, relative, duration,
                settings.ffprobe_path, settings.ffmpeg_path,
            )
        from backend.jobs.generation_job import update_generation_job_status
        update_generation_job_status(db, generation_job_id, "GENERATING_SUBTITLES", job.progress_percent)
        db.commit()


def render_or_verify_audio_duration_scenes(db: Session, generation_job_id: str) -> None:
    """Render missing scene clips and advance only after the full verified checkpoint."""
    if not _safe_id(generation_job_id, "JOB"):
        raise SceneRenderStageError("Video job identifier is invalid.")
    job = db.get(GenerationJob, generation_job_id)
    if job is None or job.status != "RENDERING_SCENES":
        raise SceneRenderStageError("Video job is not at the scene-rendering stage.")
    _run_stage(db, generation_job_id)
