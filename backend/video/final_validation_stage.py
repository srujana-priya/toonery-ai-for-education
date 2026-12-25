"""Freshly validate the recorded final MP4 before completing a video job."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.database.models import GenerationJob
from backend.video.assembly_stage import AssemblyStageError, final_video_validation_context
from backend.video.ffmpeg_assembler import VideoAssemblyError, verify_assembled_video


class FinalVideoValidationError(RuntimeError):
    """The final output or completion checkpoint failed safe validation."""


def validate_and_complete_video_job(db: Session, generation_job_id: str) -> None:
    """Verify the current plan's final output, then atomically complete its job."""
    job = db.get(GenerationJob, generation_job_id)
    if job is None:
        raise FinalVideoValidationError("Video job is unavailable for final validation.")
    if job.status == "COMPLETED":
        return
    if job.status != "ASSEMBLING":
        raise FinalVideoValidationError("Video job is not at final validation.")

    try:
        job, plan, scene_inputs, asset, target = final_video_validation_context(
            db, generation_job_id,
        )
        verified_path = verify_assembled_video(str(target), scene_inputs)
        if verified_path != str(target.resolve()) or asset.video_plan_id != plan.video_plan_id:
            raise FinalVideoValidationError("Final video validation returned inconsistent ownership.")
    except (AssemblyStageError, VideoAssemblyError, OSError, SQLAlchemyError) as exc:
        db.rollback()
        raise FinalVideoValidationError("The recorded final video did not pass validation.") from exc

    now = datetime.now(timezone.utc)
    try:
        result = db.execute(
            update(GenerationJob)
            .where(
                GenerationJob.generation_job_id == generation_job_id,
                GenerationJob.status == "ASSEMBLING",
                GenerationJob.video_plan_id == plan.video_plan_id,
            )
            .values(
                status="COMPLETED", progress_percent=100.0,
                error_message=None, completed_at=now, updated_at=now,
            )
        )
        if result.rowcount != 1:
            db.rollback()
            current = db.get(GenerationJob, generation_job_id)
            if current is not None and current.status == "COMPLETED":
                return
            raise FinalVideoValidationError("Video job state changed during final validation.")
        db.commit()
    except FinalVideoValidationError:
        raise
    except Exception as exc:
        db.rollback()
        raise FinalVideoValidationError("Final validation could not be recorded safely.") from exc
