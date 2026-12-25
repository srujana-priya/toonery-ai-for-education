"""Video generation lifecycle operations and the job-ID-only worker."""
from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from sqlalchemy import update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.config.settings import get_settings
from backend.database import repositories
from backend.database.database import get_db_session
from backend.database.models import GenerationJob, VideoPlan, VideoScene
from backend.ai.video_planner import (
    VideoPlanInputError,
    VideoPlanOutputError,
    create_video_plan,
    get_video_planner_diagnostics,
)
from backend.ai.gemini_client import (
    GeminiAPIError,
    GeminiConfigurationError,
    GeminiMalformedResponseError,
    GeminiRateLimitError,
    GeminiTimeoutError,
)
from backend.ai.groq_client import GroqError
from backend.services.video_service import (
    VideoDatabaseError,
    VideoJobNotFound,
    VideoRequestError,
    resolve_video_job_input,
)
from backend.database.repositories import get_generation_job
from backend.utils.validators import validate_identifier, validate_range
from backend.video.scene_preview import (
    FileLockTimeout,
    ScenePreviewError,
    _job_file_lock,
    render_or_verify_scene_previews,
)
from backend.video.scene_validator import SceneValidationError
from backend.video.audio_stage import AudioStageError, generate_or_verify_scene_audio
from backend.video.visual_primitives import UnsupportedVisualFeature, reject_unrenderable_plan
from backend.video.render_profiles import (
    DEFAULT_PACING_PRESET,
    DEFAULT_RENDER_STYLE,
    validate_render_selection,
)
from backend.video.scene_render_stage import (
    SceneRenderStageError,
    render_or_verify_audio_duration_scenes,
)
from backend.video.subtitle_stage import (
    SubtitleStageError,
    generate_or_verify_scene_subtitles,
)
from backend.video.synchronization_stage import (
    SynchronizationStageError,
    synchronize_or_verify_video_job,
)
from backend.video.assembly_stage import (
    AssemblyStageError,
    assemble_or_verify_video_job,
)
from backend.video.final_validation_stage import (
    FinalVideoValidationError,
    validate_and_complete_video_job,
)
from backend.video.planner_diagnostics import persist_video_planner_diagnostics

_LOGGER = logging.getLogger(__name__)

_WORKER_LOCKS_GUARD = threading.Lock()
_WORKER_LOCKS: dict[str, tuple[threading.Lock, int]] = {}
WORKER_LOCK_WAIT_SECONDS = 3.0
MAX_PLANNING_RECOVERIES = 1


class _WorkerLockBusy(RuntimeError):
    """Another invocation already owns this job, or the bounded wait expired."""


class _WorkerCheckpointReadFailed(RuntimeError):
    """A step could not read its checkpoint; preserve the current job state."""


@dataclass
class _WorkerExecution:
    execution_id: str
    previous_execution_id: str | None
    recovery_history_valid: bool
    legacy_planning_recoveries: int | None
    owner_path: Path


def _read_worker_owner(path: Path) -> tuple[str | None, bool, int | None]:
    """Read non-secret ownership metadata; never use elapsed time as liveness."""
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        # Marker absence is compatible with an older worker installation. The
        # durable database counter, not this file, controls recovery limits.
        return None, True, None
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None, False, None
    if not isinstance(record, dict):
        return None, False, None
    execution_id = record.get("execution_id")
    previous_execution_id = record.get("previous_execution_id")
    process_id = record.get("process_id")
    started_at = record.get("started_at")
    legacy_recoveries = record.get("planning_recoveries")
    if (
        not isinstance(execution_id, str)
        or len(execution_id) != 32
        or (previous_execution_id is not None
            and (not isinstance(previous_execution_id, str)
                 or len(previous_execution_id) != 32))
        or not isinstance(process_id, int)
        or isinstance(process_id, bool)
        or process_id <= 0
        or not isinstance(started_at, str)
        or not started_at
        or (legacy_recoveries is not None
            and (not isinstance(legacy_recoveries, int)
                 or isinstance(legacy_recoveries, bool)
                 or legacy_recoveries not in (0, MAX_PLANNING_RECOVERIES)))
    ):
        return None, False, None
    return execution_id, True, legacy_recoveries


def _write_worker_owner(execution: _WorkerExecution) -> None:
    """Atomically persist only safe local process/claim metadata."""
    record = {
        "execution_id": execution.execution_id,
        "previous_execution_id": execution.previous_execution_id,
        "process_id": os.getpid(),
        "started_at": datetime.now(timezone.utc).isoformat(),
    }
    temporary = execution.owner_path.with_name(
        f"{execution.owner_path.name}.{execution.execution_id}.tmp"
    )
    try:
        temporary.write_text(
            json.dumps(record, separators=(",", ":")), encoding="utf-8"
        )
        temporary.replace(execution.owner_path)
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError as exc:
            _LOGGER.warning(
                "Video worker ownership-marker cleanup failed (error=%s).",
                type(exc).__name__,
            )


@contextmanager
def _serialized_worker_lock(lock_path: Path) -> Iterator[_WorkerExecution]:
    """Boundedly serialize a job and record the current execution identity."""
    key = str(lock_path.resolve())
    deadline = time.monotonic() + WORKER_LOCK_WAIT_SECONDS
    with _WORKER_LOCKS_GUARD:
        lock, users = _WORKER_LOCKS.get(key, (threading.Lock(), 0))
        _WORKER_LOCKS[key] = (lock, users + 1)
    acquired_thread_lock = False
    try:
        acquired_thread_lock = lock.acquire(
            timeout=max(0.0, deadline - time.monotonic())
        )
        if not acquired_thread_lock:
            raise _WorkerLockBusy
        # Use the same Windows/POSIX file-lock mechanism as the media stages so
        # separate local server processes cannot execute one job concurrently.
        # A timed-out duplicate is a no-op; it must not fail the owner's job.
        try:
            with _job_file_lock(
                lock_path,
                timeout_seconds=max(0.0, deadline - time.monotonic()),
            ):
                owner_path = lock_path.with_suffix(".owner.json")
                previous_execution_id, history_valid, legacy_recoveries = (
                    _read_worker_owner(owner_path)
                )
                execution = _WorkerExecution(
                    execution_id=uuid.uuid4().hex,
                    previous_execution_id=previous_execution_id,
                    recovery_history_valid=history_valid,
                    legacy_planning_recoveries=legacy_recoveries,
                    owner_path=owner_path,
                )
                _write_worker_owner(execution)
                yield execution
        except FileLockTimeout as exc:
            raise _WorkerLockBusy from exc
    finally:
        if acquired_thread_lock:
            lock.release()
        with _WORKER_LOCKS_GUARD:
            current_lock, users = _WORKER_LOCKS[key]
            if users == 1:
                del _WORKER_LOCKS[key]
            else:
                _WORKER_LOCKS[key] = (current_lock, users - 1)

ACTIVE_STATUSES = (
    "QUEUED",
    "PLANNING",
    "RENDERING_SCENE_PREVIEWS",
    "SCENES_RENDERED",
    "GENERATING_AUDIO",
    "RENDERING_SCENES",
    "GENERATING_SUBTITLES",
    "ASSEMBLING",
)
_NEXT_STATUS = {
    "PLANNING": "RENDERING_SCENE_PREVIEWS",
    "RENDERING_SCENE_PREVIEWS": "SCENES_RENDERED",
    "SCENES_RENDERED": "GENERATING_AUDIO",
    "GENERATING_AUDIO": "RENDERING_SCENES",
    "RENDERING_SCENES": "GENERATING_SUBTITLES",
    "GENERATING_SUBTITLES": "ASSEMBLING",
}
_SAFE_ERROR_CODES = frozenset({
    "VIDEO_GENERATION_FAILED",
    "VIDEO_INPUT_UNAVAILABLE",
    "AI_GENERATION_FAILED",
    "VALIDATION_FAILED",
    "DATABASE_ERROR",
})


class GenerationJobLifecycleError(Exception):
    """Base error for controlled lifecycle operation failures."""


class GenerationJobNotFound(GenerationJobLifecycleError):
    pass


class InvalidGenerationJobTransition(GenerationJobLifecycleError):
    pass


class CompletionValidationRequired(GenerationJobLifecycleError):
    pass


class _InvalidPlannedResult(ValueError):
    """The planner did not return its documented validated-plan shape."""


def _job(db: Session, generation_job_id: str) -> GenerationJob:
    try:
        validate_identifier(generation_job_id, "JOB")
    except (TypeError, ValueError):
        raise GenerationJobNotFound from None
    result = get_generation_job(db, generation_job_id)
    if result is None or result.job_type != "VIDEO":
        raise GenerationJobNotFound
    return result


def claim_generation_job(db: Session, generation_job_id: str) -> GenerationJob:
    """Atomically claim QUEUED as PLANNING; transaction commit belongs to caller."""
    job = _job(db, generation_job_id)
    now = datetime.now(timezone.utc)
    result = db.execute(
        update(GenerationJob)
        .where(
            GenerationJob.generation_job_id == generation_job_id,
            GenerationJob.job_type == "VIDEO",
            GenerationJob.status == "QUEUED",
        )
        .values(status="PLANNING", started_at=now, updated_at=now)
    )
    if result.rowcount != 1:
        db.expire(job)
        raise InvalidGenerationJobTransition("Only a queued job can be claimed.")
    db.expire(job)
    return _job(db, generation_job_id)


def update_generation_job_status(
    db: Session,
    generation_job_id: str,
    status: str,
    progress_percent: float,
) -> GenerationJob:
    """Advance one documented stage; completion requires a later media gate."""
    job = _job(db, generation_job_id)
    if status == "COMPLETED":
        raise CompletionValidationRequired(
            "A validated final MP4 is required before a job can be completed."
        )
    if status not in _NEXT_STATUS.values() and status not in _NEXT_STATUS:
        raise InvalidGenerationJobTransition("Unsupported generation-job status transition.")
    try:
        progress_percent = validate_range(progress_percent, 0.0, 100.0, "progress_percent")
    except (TypeError, ValueError):
        raise InvalidGenerationJobTransition("Progress must be between 0 and 100.") from None
    if status != job.status and _NEXT_STATUS.get(job.status) != status:
        raise InvalidGenerationJobTransition("Generation-job stages must advance in order.")
    now = datetime.now(timezone.utc)
    result = db.execute(
        update(GenerationJob)
        .where(
            GenerationJob.generation_job_id == generation_job_id,
            GenerationJob.status == job.status,
        )
        .values(status=status, progress_percent=progress_percent, updated_at=now)
    )
    if result.rowcount != 1:
        db.expire(job)
        raise InvalidGenerationJobTransition("Generation-job state changed concurrently.")
    db.expire(job)
    return _job(db, generation_job_id)


def fail_generation_job(
    db: Session, generation_job_id: str, error_code: str
) -> GenerationJob:
    """Persist FAILED with a code-only diagnostic; caller commits the transaction."""
    job = _job(db, generation_job_id)
    if job.status == "FAILED":
        return job
    if job.status == "COMPLETED":
        raise InvalidGenerationJobTransition("A completed job cannot be changed to failed.")
    if job.status not in ACTIVE_STATUSES:
        raise InvalidGenerationJobTransition("Only an active job can be failed.")
    safe_code = (
        error_code
        if isinstance(error_code, str) and error_code in _SAFE_ERROR_CODES
        else "VIDEO_GENERATION_FAILED"
    )
    now = datetime.now(timezone.utc)
    result = db.execute(
        update(GenerationJob)
        .where(
            GenerationJob.generation_job_id == generation_job_id,
            GenerationJob.status == job.status,
        )
        .values(status="FAILED", error_message=safe_code, completed_at=now, updated_at=now)
    )
    if result.rowcount != 1:
        db.expire(job)
        raise InvalidGenerationJobTransition("Generation-job state changed concurrently.")
    db.expire(job)
    return _job(db, generation_job_id)


def _check_planner_result(plan: object, *, student_id: str, lesson_id: str) -> dict:
    """Check the planner's validator-owned envelope before persistence.

    Nested scene data is validated by ``create_video_plan`` through the
    canonical scene validator. This check protects the worker boundary and
    verifies trusted identity and server-owned plan metadata.
    """
    required = {
        "video_plan_id", "lesson_id", "student_id", "title", "scenes", "status"
    }
    profile_fields = {"visual_style", "pacing_preset"}
    if not isinstance(plan, dict) or set(plan) not in (required, required | profile_fields):
        raise _InvalidPlannedResult("Invalid validated-plan envelope.")
    plan = dict(plan)
    plan.setdefault("visual_style", DEFAULT_RENDER_STYLE)
    plan.setdefault("pacing_preset", DEFAULT_PACING_PRESET)
    try:
        validate_render_selection(plan["visual_style"], plan["pacing_preset"])
    except ValueError:
        raise _InvalidPlannedResult("Invalid validated-plan rendering selection.") from None
    try:
        validate_identifier(plan["video_plan_id"], "VPL")
        validate_identifier(plan["lesson_id"], "LES")
        validate_identifier(plan["student_id"], "STU")
    except (TypeError, ValueError):
        raise _InvalidPlannedResult("Invalid validated-plan identity.") from None
    if (
        plan["student_id"] != student_id
        or plan["lesson_id"] != lesson_id
        or plan["status"] != "VALIDATED"
        or not isinstance(plan["title"], str)
        or not plan["title"].strip()
        or not isinstance(plan["scenes"], list)
        or not plan["scenes"]
    ):
        raise _InvalidPlannedResult("Inconsistent validated-plan metadata.")

    scene_fields = {
        "scene_id", "sequence_number", "purpose", "narration", "visuals",
        "beats", "target_duration", "transitions", "emphasis",
    }
    seen_scene_ids: set[str] = set()
    for index, scene in enumerate(plan["scenes"], start=1):
        if not isinstance(scene, dict) or set(scene) != scene_fields:
            raise _InvalidPlannedResult("Invalid validated-scene envelope.")
        try:
            validate_identifier(scene["scene_id"], "SCN")
        except (TypeError, ValueError):
            raise _InvalidPlannedResult("Invalid validated-scene identity.") from None
        if (
            scene["scene_id"] in seen_scene_ids
            or scene["sequence_number"] != index
        ):
            raise _InvalidPlannedResult("Duplicate or out-of-order validated scene.")
        beats = scene["beats"]
        if not isinstance(beats, list) or not beats:
            raise _InvalidPlannedResult("Validated scene has no narration/action beats.")
        narration_parts = []
        visual_cursor = emphasis_cursor = 0
        for beat in beats:
            if not isinstance(beat, dict) or set(beat) != {
                "narration", "visual_start", "visual_end", "emphasis_start", "emphasis_end"
            }:
                raise _InvalidPlannedResult("Validated scene beat metadata is invalid.")
            if (not isinstance(beat["narration"], str) or not beat["narration"].strip()
                    or isinstance(beat["visual_start"], bool)
                    or not isinstance(beat["visual_start"], int)
                    or beat["visual_start"] != visual_cursor
                    or isinstance(beat["emphasis_start"], bool)
                    or not isinstance(beat["emphasis_start"], int)
                    or beat["emphasis_start"] != emphasis_cursor):
                raise _InvalidPlannedResult("Validated scene beat order is invalid.")
            visual_end, emphasis_end = beat["visual_end"], beat["emphasis_end"]
            if (isinstance(visual_end, bool) or not isinstance(visual_end, int)
                    or not beat["visual_start"] <= visual_end <= len(scene["visuals"])
                    or isinstance(emphasis_end, bool) or not isinstance(emphasis_end, int)
                    or not beat["emphasis_start"] <= emphasis_end <= len(scene["emphasis"])):
                raise _InvalidPlannedResult("Validated scene beat range is invalid.")
            visual_cursor, emphasis_cursor = visual_end, emphasis_end
            narration_parts.append(beat["narration"].strip())
        if (visual_cursor != len(scene["visuals"])
                or emphasis_cursor != len(scene["emphasis"])
                or " ".join(narration_parts) != scene["narration"]):
            raise _InvalidPlannedResult("Validated scene beat content does not match its scene.")
        seen_scene_ids.add(scene["scene_id"])
    try:
        reject_unrenderable_plan({"scenes": plan["scenes"]})
    except UnsupportedVisualFeature:
        raise _InvalidPlannedResult("Validated plan contains a primitive unsupported by the renderer.") from None
    return plan


def _persist_validated_plan(
    db: Session,
    job: GenerationJob,
    plan: dict,
    *,
    level: int,
    content_version: str | None,
) -> None:
    """Persist the plan, scenes, job link, and next status in one transaction."""
    now = datetime.now(timezone.utc)
    snapshot = {"source_lesson_id": job.lesson_id, "level": level}
    if content_version is not None:
        snapshot["content_version"] = content_version
    persisted_json = dict(plan)
    persisted_json["input_snapshot"] = snapshot
    plan_json = json.dumps(
        persisted_json, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    )

    repositories.create_video_plan(
        db,
        VideoPlan(
            video_plan_id=plan["video_plan_id"],
            lesson_id=job.lesson_id,
            student_id=job.student_id,
            plan_json=plan_json,
            status="VALIDATED",
            created_at=now,
            updated_at=now,
        ),
    )
    for scene in plan["scenes"]:
        repositories.create_video_scene(
            db,
            VideoScene(
                scene_id=scene["scene_id"],
                video_plan_id=plan["video_plan_id"],
                lesson_id=job.lesson_id,
                sequence_number=scene["sequence_number"],
                purpose=scene["purpose"],
                narration=scene["narration"],
                visual_json=json.dumps(
                    scene["visuals"], ensure_ascii=False, separators=(",", ":"), allow_nan=False
                ),
                target_duration=scene["target_duration"],
                transitions_json=json.dumps(
                    scene["transitions"], ensure_ascii=False, separators=(",", ":"), allow_nan=False
                ),
                emphasis_json=json.dumps(
                    scene["emphasis"], ensure_ascii=False, separators=(",", ":"), allow_nan=False
                ),
                actual_duration=None,
                status="VALIDATED",
                created_at=now,
                updated_at=now,
            ),
        )

    # Flush all plan/scene rows before publishing the job association or state.
    db.flush()
    job.video_plan_id = plan["video_plan_id"]
    repositories.update_generation_job(db, job)
    update_generation_job_status(
        db, job.generation_job_id, "RENDERING_SCENE_PREVIEWS", job.progress_percent
    )


def _failure_code(error: Exception) -> str:
    if isinstance(error, (VideoRequestError, VideoJobNotFound)):
        return "VIDEO_INPUT_UNAVAILABLE"
    if isinstance(error, (VideoDatabaseError, SQLAlchemyError)):
        return "DATABASE_ERROR"
    if isinstance(
        error,
        (
            GroqError,
            GeminiAPIError,
            GeminiConfigurationError,
            GeminiMalformedResponseError,
            GeminiRateLimitError,
            GeminiTimeoutError,
        ),
    ):
        return "AI_GENERATION_FAILED"
    if isinstance(error, (VideoPlanOutputError, SceneValidationError)):
        return "VALIDATION_FAILED"
    if isinstance(error, (VideoPlanInputError, _InvalidPlannedResult)):
        return "VALIDATION_FAILED"
    if isinstance(error, ScenePreviewError):
        return "VIDEO_GENERATION_FAILED"
    if isinstance(error, AudioStageError):
        return "VIDEO_GENERATION_FAILED"
    if isinstance(error, SceneRenderStageError):
        return "VIDEO_GENERATION_FAILED"
    if isinstance(error, SubtitleStageError):
        return "VIDEO_GENERATION_FAILED"
    if isinstance(error, SynchronizationStageError):
        return "VIDEO_GENERATION_FAILED"
    if isinstance(error, AssemblyStageError):
        return "VIDEO_GENERATION_FAILED"
    if isinstance(error, FinalVideoValidationError):
        return "VIDEO_GENERATION_FAILED"
    return "VIDEO_GENERATION_FAILED"


def _record_planning_failure(
    generation_job_id: str, error_code: str, *, expected_status: str = "PLANNING"
) -> None:
    """Mark a job failed only if it still has the state observed by this worker."""
    failure_db = get_db_session()
    try:
        job = _job(failure_db, generation_job_id)
        if job.status != expected_status:
            return
        fail_generation_job(failure_db, generation_job_id, error_code)
        failure_db.commit()
    except Exception:
        failure_db.rollback()
        # Only a canonical code is logged; exception details can contain SQL,
        # provider data, or paths and are intentionally omitted.
        _LOGGER.error("Could not persist video generation failure (code=%s).", error_code)
    finally:
        failure_db.close()


def _run_video_generation_job_step(generation_job_id: str) -> None:
    """Run one checkpointed worker step using a short-lived DB session."""
    try:
        db = get_db_session()
    except Exception as exc:
        _LOGGER.error(
            "Video planning could not open a checkpoint session (error_type=%s).",
            type(exc).__name__,
        )
        raise _WorkerCheckpointReadFailed from None
    try:
        try:
            job = _job(db, generation_job_id)
        except GenerationJobNotFound:
            _LOGGER.warning("Video planning skipped: job is unavailable.")
            return
        except Exception as exc:
            _LOGGER.error(
                "Video planning could not read the checkpoint (error_type=%s).",
                type(exc).__name__,
            )
            raise _WorkerCheckpointReadFailed from None
        if job.status == "QUEUED" and job.video_plan_id is not None:
            _LOGGER.error("Video planning failed (code=VALIDATION_FAILED).")
            _record_planning_failure(
                generation_job_id, "VALIDATION_FAILED", expected_status="QUEUED"
            )
            return
        if job.status == "PLANNING" and job.video_plan_id is not None:
            _LOGGER.error("Video planning failed (code=VALIDATION_FAILED).")
            _record_planning_failure(generation_job_id, "VALIDATION_FAILED")
            return
        if job.status not in {
            "QUEUED", "RENDERING_SCENE_PREVIEWS", "SCENES_RENDERED", "GENERATING_AUDIO",
            "RENDERING_SCENES", "GENERATING_SUBTITLES", "ASSEMBLING",
        }:
            _LOGGER.info("Video generation skipped: job is outside the implemented stages.")
            return

        if job.status == "QUEUED":
            try:
                claim_generation_job(db, generation_job_id)
                db.commit()
            except InvalidGenerationJobTransition:
                db.rollback()
                # A competing invocation won the compare-and-set claim.
                return
            except SQLAlchemyError:
                db.rollback()
                _LOGGER.error("Video planning failed (code=DATABASE_ERROR).")
                # Only fail a row still visibly queued. If a commit had an
                # uncertain outcome and another invocation owns PLANNING, leave
                # that worker's state untouched.
                _record_planning_failure(
                    generation_job_id, "DATABASE_ERROR", expected_status="QUEUED"
                )
                return

            try:
                resolved = resolve_video_job_input(db, generation_job_id)
                # End the read transaction before the provider call.
                db.rollback()
                plan = create_video_plan(
                    resolved.lesson_content,
                    student_id=job.student_id,
                    lesson_id=resolved.lesson_id,
                    student_notes=resolved.student_notes,
                )
                plan = _check_planner_result(
                    plan, student_id=job.student_id, lesson_id=resolved.lesson_id
                )

                current = _job(db, generation_job_id)
                if current.status != "PLANNING" or current.video_plan_id is not None:
                    raise _InvalidPlannedResult("Job changed during planning.")
                _persist_validated_plan(
                    db,
                    current,
                    plan,
                    level=resolved.level,
                    content_version=resolved.content_version,
                )
                db.commit()
            except Exception as exc:
                db.rollback()
                error_code = _failure_code(exc)
                diagnostics = get_video_planner_diagnostics(exc)
                if diagnostics is not None:
                    try:
                        persist_video_planner_diagnostics(
                            generation_job_id,
                            diagnostics,
                            generated_root=get_settings().generated_root,
                        )
                    except Exception as diagnostic_error:
                        # Durability is best-effort; never replace the safe job
                        # failure with a diagnostics-file failure. Do not log
                        # exception text, which may contain sensitive data.
                        _LOGGER.error(
                            "Could not persist sanitized video planner diagnostics "
                            "(error_type=%s).",
                            type(diagnostic_error).__name__,
                        )
                    # Diagnostics contain only allowlisted, bounded metadata;
                    # never log the exception, prompt, or provider response body.
                    _LOGGER.error(
                        "Video planning provider diagnostics: %s",
                        json.dumps(diagnostics, ensure_ascii=True, separators=(",", ":")),
                    )
                _LOGGER.error("Video planning failed (code=%s).", error_code)
                _record_planning_failure(generation_job_id, error_code)
                return

        current = _job(db, generation_job_id)
        if current.status in {"RENDERING_SCENE_PREVIEWS", "SCENES_RENDERED"}:
            expected_status = current.status
            try:
                render_or_verify_scene_previews(db, generation_job_id)
            except Exception as exc:
                db.rollback()
                error_code = _failure_code(exc)
                _LOGGER.error("Video preview stage failed (code=%s).", error_code)
                _record_planning_failure(
                    generation_job_id, error_code, expected_status=expected_status
                )
                return

            try:
                current = _job(db, generation_job_id)
                # A preview pass must have committed its verified checkpoint.
                # Resumed SCENES_RENDERED jobs are reverified by the same stage.
                if current.status != "SCENES_RENDERED":
                    return
                update_generation_job_status(
                    db, generation_job_id, "GENERATING_AUDIO", current.progress_percent
                )
                db.commit()
            except Exception as exc:
                db.rollback()
                error_code = _failure_code(exc)
                _LOGGER.error("Audio stage could not start (code=%s).", error_code)
                _record_planning_failure(
                    generation_job_id, error_code, expected_status="SCENES_RENDERED"
                )
                return

        current = _job(db, generation_job_id)
        if current.status == "GENERATING_AUDIO":
            try:
                generate_or_verify_scene_audio(db, generation_job_id)
            except Exception as exc:
                db.rollback()
                error_code = _failure_code(exc)
                _LOGGER.error("Video audio stage failed (code=%s).", error_code)
                _record_planning_failure(
                    generation_job_id, error_code, expected_status="GENERATING_AUDIO"
                )
        elif current.status == "RENDERING_SCENES":
            try:
                render_or_verify_audio_duration_scenes(db, generation_job_id)
            except Exception as exc:
                db.rollback()
                error_code = _failure_code(exc)
                _LOGGER.error("Video scene-render stage failed (code=%s).", error_code)
                _record_planning_failure(
                    generation_job_id, error_code, expected_status="RENDERING_SCENES"
                )
        elif current.status == "GENERATING_SUBTITLES":
            try:
                generate_or_verify_scene_subtitles(db, generation_job_id)
            except Exception as exc:
                db.rollback()
                error_code = _failure_code(exc)
                _LOGGER.error("Video subtitle stage failed (code=%s).", error_code)
                _record_planning_failure(
                    generation_job_id, error_code, expected_status="GENERATING_SUBTITLES"
                )
        elif current.status == "ASSEMBLING":
            try:
                synchronize_or_verify_video_job(db, generation_job_id)
                assemble_or_verify_video_job(db, generation_job_id)
                validate_and_complete_video_job(db, generation_job_id)
            except Exception as exc:
                db.rollback()
                error_code = _failure_code(exc)
                _LOGGER.error("Video synchronization/assembly/validation stage failed (code=%s).", error_code)
                _record_planning_failure(
                    generation_job_id, error_code, expected_status="ASSEMBLING"
                )
    finally:
        db.close()


def _read_job_status(generation_job_id: str) -> str | None:
    """Read a checkpoint without keeping a transaction open during work."""
    db: Session | None = None
    try:
        db = get_db_session()
        return _job(db, generation_job_id).status
    except GenerationJobNotFound:
        return None
    except Exception as exc:
        _LOGGER.error(
            "Video worker could not inspect its checkpoint (error_type=%s).",
            type(exc).__name__,
        )
        return None
    finally:
        if db is not None:
            try:
                db.rollback()
            except Exception as exc:
                _LOGGER.warning(
                    "Video worker checkpoint rollback failed (error_type=%s).",
                    type(exc).__name__,
                )
            try:
                db.close()
            except Exception as exc:
                _LOGGER.warning(
                    "Video worker checkpoint session close failed (error_type=%s).",
                    type(exc).__name__,
                )


def _recover_abandoned_planning(
    generation_job_id: str, execution: _WorkerExecution
) -> None:
    """Requeue a plan-less PLANNING claim only while holding its exclusive lock.

    The OS lock, not a claim-age threshold, proves that no cooperating worker
    still owns the previous execution. One recovery is allowed; repeated
    interruption or corrupt recovery metadata fails safely instead of looping.
    """
    db = get_db_session()
    try:
        job = _job(db, generation_job_id)
        if job.status != "PLANNING" or job.video_plan_id is not None:
            return
        recovery_count = job.planning_recovery_count
        # Read the former sidecar counter once during rollout so an intact
        # pre-migration marker cannot grant an extra planning recovery. The
        # database counter is authoritative after this compatibility boundary.
        if execution.legacy_planning_recoveries is not None:
            recovery_count = max(
                recovery_count, execution.legacy_planning_recoveries
            )
        if (
            not execution.recovery_history_valid
            or isinstance(recovery_count, bool)
            or not isinstance(recovery_count, int)
            or recovery_count < 0
            or recovery_count >= MAX_PLANNING_RECOVERIES
        ):
            fail_generation_job(db, generation_job_id, "VIDEO_GENERATION_FAILED")
            db.commit()
            return

        # Persist the retry budget and state transition in one compare-and-set.
        # The job row remains authoritative even if local lock metadata is lost.
        now = datetime.now(timezone.utc)
        result = db.execute(
            update(GenerationJob)
            .where(
                GenerationJob.generation_job_id == generation_job_id,
                GenerationJob.job_type == "VIDEO",
                GenerationJob.status == "PLANNING",
                GenerationJob.video_plan_id.is_(None),
                GenerationJob.planning_recovery_count == recovery_count,
            )
            .values(
                status="QUEUED",
                planning_recovery_count=recovery_count + 1,
                progress_percent=0.0,
                error_message=None,
                started_at=None,
                completed_at=None,
                updated_at=now,
            )
        )
        if result.rowcount != 1:
            db.rollback()
            return
        db.commit()
        _LOGGER.warning(
            "Recovered abandoned plan-less video planning claim (job=%s, prior_execution=%s).",
            generation_job_id,
            execution.previous_execution_id or "legacy-marker-unavailable",
        )
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _fail_owned_worker_after_unexpected_error(generation_job_id: str) -> None:
    """Fail only a readable active checkpoint while the caller holds its lock."""
    status = _read_job_status(generation_job_id)
    if status in ACTIVE_STATUSES:
        _record_planning_failure(
            generation_job_id,
            "VIDEO_GENERATION_FAILED",
            expected_status=status,
        )


def run_video_generation_job(generation_job_id: str) -> None:
    """Continue committed stages until terminal success or failure.

    Each step owns a short-lived DB session and retains its committed
    checkpoint. The dispatcher is bounded by the finite lifecycle and never
    retries a FAILED job or repeats a stage that already advanced.
    """
    try:
        validate_identifier(generation_job_id, "JOB")
    except (TypeError, ValueError):
        _LOGGER.warning("Video worker skipped an invalid job identifier.")
        return

    try:
        lock_path = (
            get_settings().generated_root.resolve()
            / ".video-worker-locks"
            / f"{generation_job_id}.lock"
        )
        with _serialized_worker_lock(lock_path) as execution:
            try:
                if _read_job_status(generation_job_id) == "PLANNING":
                    _recover_abandoned_planning(generation_job_id, execution)

                previous_status: str | None = None
                # A valid job can cross fewer than this many status boundaries.
                # The finite guard prevents a faulty stage from looping forever.
                for _ in range(len(ACTIVE_STATUSES) + 1):
                    before = _read_job_status(generation_job_id)
                    if before is None or before in {"COMPLETED", "FAILED"}:
                        return
                    if previous_status is not None and before != previous_status:
                        _LOGGER.warning(
                            "Video worker checkpoint changed outside its lock; stopping safely."
                        )
                        return

                    _run_video_generation_job_step(generation_job_id)
                    after = _read_job_status(generation_job_id)
                    if after is None or after in {"COMPLETED", "FAILED"}:
                        return
                    if after == before:
                        # An owned, readable active checkpoint that failed to
                        # advance is a controlled failure, not a silent exit.
                        _record_planning_failure(
                            generation_job_id,
                            "VIDEO_GENERATION_FAILED",
                            expected_status=before,
                        )
                        return
                    previous_status = after

                final_status = _read_job_status(generation_job_id)
                if final_status in ACTIVE_STATUSES:
                    _LOGGER.error("Video worker reached its bounded stage limit.")
                    _record_planning_failure(
                        generation_job_id,
                        "VIDEO_GENERATION_FAILED",
                        expected_status=final_status,
                    )
            except _WorkerCheckpointReadFailed:
                # The step's initial checkpoint read failed. A successful
                # status read before the step does not make this a no-progress
                # failure; retain the persisted state for a later invocation.
                return
            except Exception as exc:
                # The per-job lock proves this invocation owns the execution.
                # A database read failure returns None, so no status is changed
                # unless a current active state can be read and compare-set.
                _LOGGER.error(
                    "Video worker stopped unexpectedly (error_type=%s, code=VIDEO_GENERATION_FAILED).",
                    type(exc).__name__,
                )
                try:
                    _fail_owned_worker_after_unexpected_error(generation_job_id)
                except Exception as failure_exc:
                    _LOGGER.error(
                        "Video worker failure persistence was unavailable (error_type=%s).",
                        type(failure_exc).__name__,
                    )
    except _WorkerLockBusy:
        # A duplicate invocation is not a failed job and cannot mutate the
        # active owner's status. The lock timeout is a bounded no-op.
        _LOGGER.info("Video worker duplicate invocation skipped while another owner is active.")
    except Exception as exc:
        # Lock acquisition or ownership-marker persistence failed before this
        # invocation could prove ownership; preserve the current job state.
        _LOGGER.error(
            "Video worker could not establish ownership (error_type=%s).",
            type(exc).__name__,
        )
