"""FastAPI application with session authentication and curriculum routes."""
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.middleware.sessions import SessionMiddleware

from backend.api import assessments, auth, courses, dashboard, history, lessons, learning_paths, progress, recommendations, students, videos, knowledge
from backend.config.settings import get_settings
from backend.database.database import get_db_session, init_database
from backend.services.curriculum_service import initialize_default_curriculum


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_database()
    db = get_db_session()
    try:
        initialize_default_curriculum(db)
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    application = FastAPI(title="WH", lifespan=lifespan)
    application.add_middleware(
        SessionMiddleware,
        secret_key=settings.session_secret,
        session_cookie=settings.session_cookie_name,
        same_site="lax",
        https_only=False,
    )
    application.include_router(auth.router)
    application.include_router(students.router)
    application.include_router(courses.router)
    application.include_router(learning_paths.router)
    application.include_router(lessons.router)
    application.include_router(videos.router)
    application.include_router(assessments.router)
    application.include_router(knowledge.router)
    application.include_router(progress.router)
    application.include_router(history.router)
    application.include_router(dashboard.router)
    application.include_router(recommendations.router)

    @application.exception_handler(HTTPException)
    async def http_error_handler(_request: Request, exc: HTTPException):
        detail = exc.detail
        if isinstance(detail, dict) and isinstance(detail.get("code"), str) and isinstance(detail.get("message"), str):
            code, message = detail["code"], detail["message"]
        else:
            code, message = "INVALID_INPUT", str(detail)
        return JSONResponse(
            status_code=exc.status_code,
            content={"success": False, "data": None, "error": {"code": code, "message": message}},
            headers=exc.headers,
        )

    @application.exception_handler(RequestValidationError)
    async def request_validation_error_handler(_request: Request, _exc: RequestValidationError):
        return JSONResponse(
            status_code=400,
            content={"success": False, "data": None, "error": {"code": "INVALID_INPUT", "message": "The request body is invalid."}},
        )

    return application


app = create_app()
