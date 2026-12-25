"""Thin HTTP routes for registration, login, and logout."""
from datetime import timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.api.dependencies import get_db
from backend.schemas.auth import (
    LoginRequest,
    LoginResponse,
    LogoutResponse,
    RegistrationRequest,
    RegistrationResponse,
)
from backend.services.auth_service import (
    EmailAlreadyExistsError,
    InvalidCredentialsError,
    authenticate_student,
    register_student,
)

router = APIRouter()


def _utc_iso(value) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _database_error(db: Session) -> HTTPException:
    db.rollback()
    return HTTPException(status_code=500, detail={"code": "DATABASE_ERROR", "message": "A database operation failed."})


@router.post("/auth/register", status_code=201, response_model=RegistrationResponse)
def register(payload: RegistrationRequest, db: Session = Depends(get_db)):
    try:
        student = register_student(db, payload.name, payload.email, payload.password)
        db.commit()
    except EmailAlreadyExistsError:
        db.rollback()
        raise HTTPException(status_code=409, detail={"code": "EMAIL_ALREADY_EXISTS", "message": "An account with this email already exists."})
    except SQLAlchemyError:
        raise _database_error(db)
    return {
        "success": True,
        "data": {"student_id": student.student_id, "name": student.name, "email": student.email, "created_at": _utc_iso(student.created_at)},
        "error": None,
    }


@router.post("/auth/login", response_model=LoginResponse)
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    # Remove any prior identity first. A failed login cannot leave an old session active.
    request.session.clear()
    try:
        student = authenticate_student(db, payload.email, payload.password)
        db.commit()
    except InvalidCredentialsError:
        db.rollback()
        raise HTTPException(status_code=401, detail={"code": "INVALID_CREDENTIALS", "message": "Email or password is incorrect."})
    except SQLAlchemyError:
        raise _database_error(db)

    # The signed cookie is created only after the last_login_at transaction commits.
    request.session["student_id"] = student.student_id
    return {"success": True, "data": {"student_id": student.student_id, "name": student.name, "email": student.email}, "error": None}


@router.post("/auth/logout", response_model=LogoutResponse)
def logout(request: Request):
    request.session.clear()
    return {"success": True, "data": {"message": "Logged out successfully."}, "error": None}
