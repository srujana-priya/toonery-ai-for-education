"""Video job routes with job-ID-only background worker dispatch."""
import math

from fastapi import APIRouter, BackgroundTasks, Body, Depends, HTTPException
from fastapi.responses import FileResponse, JSONResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.api.dependencies import get_current_student_id, get_db
from backend.database.models import GeneratedAsset, GenerationJob, VideoPlan, VideoScene
from backend.jobs.generation_job import ACTIVE_STATUSES, run_video_generation_job
from backend.schemas.video import (
    GenerationJobStatusResponse,
    LessonVideoStatusResponse,
    VideoGenerationRequest,
    VideoGenerationResponse,
)
from backend.services.video_service import (
    ActiveVideoJobExists,
    VideoDatabaseError,
    VideoJobNotFound,
    VideoRequestError,
    create_video_generation_job,
    get_owned_generation_job,
)
from backend.services.curriculum_service import CurriculumAccessDenied, get_accessible_lesson
from backend.utils.files import (
    get_final_video_path,
    get_scene_file_path,
    project_relative_path,
    resolve_project_path,
)
from backend.video.subtitle_generator import SubtitleGenerationError, parse_srt

router = APIRouter(tags=["videos"])


def _accessible_lesson_or_404(db: Session, lesson_id: str, student_id: str):
    try:
        lesson = get_accessible_lesson(db, lesson_id, student_id)
    except CurriculumAccessDenied:
        raise HTTPException(
            status_code=403,
            detail={"code": "FORBIDDEN", "message": "The requested lesson is not available."},
        ) from None
    if lesson is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "LESSON_NOT_FOUND", "message": "The requested lesson was not found."},
        )
    return lesson


def _latest_video_job(db: Session, student_id: str, lesson_id: str) -> GenerationJob | None:
    return db.scalars(
        select(GenerationJob)
        .where(
            GenerationJob.student_id == student_id,
            GenerationJob.lesson_id == lesson_id,
            GenerationJob.job_type == "VIDEO",
        )
        .order_by(GenerationJob.created_at.desc(), GenerationJob.generation_job_id.desc())
        .limit(1)
    ).first()


def _completed_video_file(
    db: Session, job: GenerationJob, student_id: str, lesson_id: str,
):
    if job.status != "COMPLETED" or not job.video_plan_id:
        raise HTTPException(
            status_code=409,
            detail={"code": "VIDEO_NOT_READY", "message": "The validated video is not available yet."},
        )
    plan = db.get(VideoPlan, job.video_plan_id)
    if plan is None or plan.student_id != student_id or plan.lesson_id != lesson_id:
        raise HTTPException(
            status_code=500,
            detail={"code": "VIDEO_ASSET_UNAVAILABLE", "message": "The validated video asset is unavailable."},
        )
    records = list(db.scalars(select(GeneratedAsset).where(
        GeneratedAsset.student_id == student_id,
        GeneratedAsset.lesson_id == lesson_id,
        GeneratedAsset.video_plan_id == job.video_plan_id,
        GeneratedAsset.scene_id.is_(None),
        GeneratedAsset.asset_type == "FINAL_VIDEO",
    )).all())
    target = get_final_video_path(student_id, lesson_id).resolve()
    relative = project_relative_path(target)
    if len(records) != 1:
        raise HTTPException(
            status_code=500,
            detail={"code": "VIDEO_ASSET_UNAVAILABLE", "message": "The validated video asset is unavailable."},
        )
    asset = records[0]
    try:
        recorded_path = resolve_project_path(asset.file_path)
        valid = (
            asset.file_path == relative
            and recorded_path == target
            and target.is_file()
            and target.stat().st_size > 0
            and asset.file_size == target.stat().st_size
            and asset.student_id == job.student_id
            and asset.lesson_id == job.lesson_id
            and asset.video_plan_id == job.video_plan_id
            and asset.scene_id is None
            and asset.asset_type == "FINAL_VIDEO"
        )
    except (OSError, TypeError, ValueError):
        valid = False
    if not valid:
        raise HTTPException(
            status_code=500,
            detail={"code": "VIDEO_ASSET_UNAVAILABLE", "message": "The validated video asset is unavailable."},
        )
    return target, relative


def _srt_timestamp(milliseconds: int) -> str:
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    seconds, millis = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def _completed_video_subtitles(db: Session, job: GenerationJob, student_id: str, lesson_id: str) -> str:
    if job.status != "COMPLETED" or not job.video_plan_id:
        raise HTTPException(
            status_code=409,
            detail={"code": "VIDEO_NOT_READY", "message": "Validated video subtitles are not available yet."},
        )
    plan = db.get(VideoPlan, job.video_plan_id)
    if plan is None or plan.student_id != student_id or plan.lesson_id != lesson_id:
        raise HTTPException(
            status_code=500,
            detail={"code": "VIDEO_SUBTITLES_UNAVAILABLE", "message": "Validated subtitles are unavailable."},
        )
    scenes = list(db.scalars(select(VideoScene).where(
        VideoScene.video_plan_id == job.video_plan_id,
        VideoScene.lesson_id == lesson_id,
    ).order_by(VideoScene.sequence_number)).all())
    if not scenes or [row.sequence_number for row in scenes] != list(range(1, len(scenes) + 1)):
        raise HTTPException(
            status_code=500,
            detail={"code": "VIDEO_SUBTITLES_UNAVAILABLE", "message": "Validated subtitles are unavailable."},
        )
    output: list[str] = []
    offset_ms = 0
    cue_number = 1
    for scene in scenes:
        if (scene.status != "SYNCHRONIZED" or scene.actual_duration is None
                or not isinstance(scene.actual_duration, (int, float))
                or isinstance(scene.actual_duration, bool)
                or not math.isfinite(float(scene.actual_duration))
                or scene.actual_duration <= 0):
            raise HTTPException(
                status_code=500,
                detail={"code": "VIDEO_SUBTITLES_UNAVAILABLE", "message": "Validated subtitles are unavailable."},
            )
        assets = list(db.scalars(select(GeneratedAsset).where(
            GeneratedAsset.student_id == student_id,
            GeneratedAsset.lesson_id == lesson_id,
            GeneratedAsset.video_plan_id == job.video_plan_id,
            GeneratedAsset.scene_id == scene.scene_id,
            GeneratedAsset.asset_type == "SUBTITLE",
        )).all())
        expected = get_scene_file_path(student_id, lesson_id, scene.sequence_number, "srt").resolve()
        try:
            if (len(assets) != 1
                    or assets[0].video_plan_id != job.video_plan_id
                    or assets[0].scene_id != scene.scene_id
                    or assets[0].asset_type != "SUBTITLE"
                    or assets[0].file_path != project_relative_path(expected)
                    or resolve_project_path(assets[0].file_path) != expected):
                raise ValueError("subtitle asset association is invalid")
            path = expected
            if (not path.is_file() or path.stat().st_size <= 0
                    or assets[0].file_size != path.stat().st_size
                    or assets[0].video_plan_id != job.video_plan_id
                    or assets[0].student_id != student_id or assets[0].lesson_id != lesson_id):
                raise ValueError("subtitle asset metadata is invalid")
            cues = parse_srt(path.read_text(encoding="utf-8"), float(scene.actual_duration))
        except (OSError, UnicodeError, TypeError, ValueError, SubtitleGenerationError):
            raise HTTPException(
                status_code=500,
                detail={"code": "VIDEO_SUBTITLES_UNAVAILABLE", "message": "Validated subtitles are unavailable."},
            ) from None
        for cue in cues:
            start = offset_ms + int(cue["start_ms"])
            end = offset_ms + int(cue["end_ms"])
            output.extend((str(cue_number), f"{_srt_timestamp(start)} --> {_srt_timestamp(end)}", str(cue["text"]), ""))
            cue_number += 1
        offset_ms += round(float(scene.actual_duration) * 1000)
    return "\r\n".join(output).rstrip() + "\r\n"


@router.post(
    "/lessons/{lesson_id}/video",
    response_model=VideoGenerationResponse,
    status_code=201,
)
def create_video_request(
    lesson_id: str,
    background_tasks: BackgroundTasks,
    payload: VideoGenerationRequest | None = Body(default=None),
    db: Session = Depends(get_db),
    student_id: str = Depends(get_current_student_id),
):
    try:
        job = create_video_generation_job(
            db,
            student_id,
            lesson_id,
            None if payload is None else payload.level,
        )
    except ActiveVideoJobExists as exc:
        # A duplicate POST can recover a lost in-process dispatch for any
        # active checkpoint. The worker lock makes live-owner duplicates a
        # bounded no-op and safely resumes abandoned persisted checkpoints.
        if exc.status in ACTIVE_STATUSES:
            background_tasks.add_task(
                run_video_generation_job, exc.generation_job_id
            )
            return JSONResponse(
                status_code=409,
                content={
                    "success": False,
                    "data": None,
                    "error": {
                        "code": "ACTIVE_VIDEO_JOB_EXISTS",
                        "message": "An active video job already exists for this lesson.",
                    },
                },
                background=background_tasks,
            )
        raise HTTPException(
            status_code=409,
            detail={"code": "ACTIVE_VIDEO_JOB_EXISTS", "message": "An active video job already exists for this lesson."},
        ) from None
    except VideoRequestError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": str(exc)},
        ) from None
    except VideoDatabaseError:
        raise HTTPException(
            status_code=500,
            detail={"code": "DATABASE_ERROR", "message": "The video job could not be created."},
        ) from None

    # The service commits before returning; the worker receives only its ID
    # and creates its own database session.
    background_tasks.add_task(run_video_generation_job, job.generation_job_id)

    return {
        "success": True,
        "data": {
            "generation_job_id": job.generation_job_id,
            "lesson_id": job.lesson_id,
            "video_plan_id": job.video_plan_id,
            "status": job.status,
            "progress_percent": job.progress_percent,
        },
        "error": None,
    }


@router.get(
    "/generation-jobs/{generation_job_id}",
    response_model=GenerationJobStatusResponse,
)
def get_generation_job_status(
    generation_job_id: str,
    db: Session = Depends(get_db),
    student_id: str = Depends(get_current_student_id),
):
    try:
        job = get_owned_generation_job(db, student_id, generation_job_id)
    except VideoRequestError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": str(exc)},
        ) from None
    except VideoJobNotFound:
        raise HTTPException(
            status_code=404,
            detail={"code": "GENERATION_JOB_NOT_FOUND", "message": "The requested job was not found."},
        ) from None
    except VideoDatabaseError:
        raise HTTPException(
            status_code=500,
            detail={"code": "DATABASE_ERROR", "message": "The video job could not be retrieved."},
        ) from None
    return {
        "success": True,
        "data": {
            "generation_job_id": job.generation_job_id,
            "lesson_id": job.lesson_id,
            "video_plan_id": job.video_plan_id,
            "job_type": job.job_type,
            "status": job.status,
            "progress_percent": job.progress_percent,
            "error_message": job.error_message,
        },
        "error": None,
    }


@router.get(
    "/lessons/{lesson_id}/video",
    response_model=LessonVideoStatusResponse,
)
def get_lesson_video_status(
    lesson_id: str,
    db: Session = Depends(get_db),
    student_id: str = Depends(get_current_student_id),
):
    _accessible_lesson_or_404(db, lesson_id, student_id)
    job = _latest_video_job(db, student_id, lesson_id)
    if job is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "VIDEO_NOT_FOUND", "message": "No video generation request exists for this lesson."},
        )
    final_video_path = None
    if job.status == "COMPLETED":
        _path, final_video_path = _completed_video_file(db, job, student_id, lesson_id)
    return {
        "success": True,
        "data": {
            "generation_job_id": job.generation_job_id,
            "status": job.status,
            "final_video_path": final_video_path,
        },
        "error": None,
    }


@router.get("/lessons/{lesson_id}/video/media")
def get_lesson_video_media(
    lesson_id: str,
    db: Session = Depends(get_db),
    student_id: str = Depends(get_current_student_id),
):
    _accessible_lesson_or_404(db, lesson_id, student_id)
    job = _latest_video_job(db, student_id, lesson_id)
    if job is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "VIDEO_NOT_FOUND", "message": "No video generation request exists for this lesson."},
        )
    path, _relative = _completed_video_file(db, job, student_id, lesson_id)
    return FileResponse(
        path,
        media_type="video/mp4",
        filename="lesson-video.mp4",
        headers={"Cache-Control": "private, no-store"},
    )


@router.get("/lessons/{lesson_id}/video/subtitles")
def get_lesson_video_subtitles(
    lesson_id: str,
    db: Session = Depends(get_db),
    student_id: str = Depends(get_current_student_id),
):
    _accessible_lesson_or_404(db, lesson_id, student_id)
    job = _latest_video_job(db, student_id, lesson_id)
    if job is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "VIDEO_NOT_FOUND", "message": "No video generation request exists for this lesson."},
        )
    content = _completed_video_subtitles(db, job, student_id, lesson_id)
    return Response(
        content=content,
        media_type="application/x-subrip",
        headers={
            "Content-Disposition": 'attachment; filename="lesson-subtitles.srt"',
            "Cache-Control": "private, no-store",
        },
    )
