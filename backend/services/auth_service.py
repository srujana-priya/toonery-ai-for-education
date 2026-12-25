"""Student registration and password authentication for WH V1."""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from datetime import datetime, timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.database.models import Student
from backend.database.repositories import (
    create_student,
    get_student_by_email,
    update_student_last_login,
)
from backend.utils.ids import generate_student_id

PBKDF2_ITERATIONS = 600_000
PBKDF2_SALT_BYTES = 16
PBKDF2_DERIVED_KEY_BYTES = 32
_PASSWORD_SCHEME = "pbkdf2_sha256"


class EmailAlreadyExistsError(Exception):
    """The requested email is already registered."""


class InvalidCredentialsError(Exception):
    """Email/password pair is invalid or the account is inactive."""


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(PBKDF2_SALT_BYTES)
    derived_key = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS, dklen=PBKDF2_DERIVED_KEY_BYTES
    )
    salt_b64 = base64.b64encode(salt).decode("ascii")
    key_b64 = base64.b64encode(derived_key).decode("ascii")
    return f"{_PASSWORD_SCHEME}${PBKDF2_ITERATIONS}${salt_b64}${key_b64}"


def verify_password(password: str, encoded_hash: str) -> bool:
    try:
        scheme, iterations_text, salt_text, expected_text = encoded_hash.split("$")
        if scheme != _PASSWORD_SCHEME or int(iterations_text) != PBKDF2_ITERATIONS:
            return False
        salt = base64.b64decode(salt_text, validate=True)
        expected = base64.b64decode(expected_text, validate=True)
        if len(salt) != PBKDF2_SALT_BYTES or len(expected) != PBKDF2_DERIVED_KEY_BYTES:
            return False
        actual = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS, dklen=PBKDF2_DERIVED_KEY_BYTES
        )
        return hmac.compare_digest(actual, expected)
    except (AttributeError, TypeError, ValueError):
        return False


def register_student(db: Session, name: str, email: str, password: str) -> Student:
    if get_student_by_email(db, email) is not None:
        raise EmailAlreadyExistsError
    now = datetime.now(timezone.utc)
    student = Student(
        student_id=generate_student_id(),
        name=name,
        email=email,
        password_hash=hash_password(password),
        created_at=now,
        updated_at=now,
        is_active=True,
    )
    try:
        return create_student(db, student)
    except IntegrityError as exc:
        db.rollback()
        if get_student_by_email(db, email) is not None:
            raise EmailAlreadyExistsError from exc
        raise


def authenticate_student(db: Session, email: str, password: str) -> Student:
    student = get_student_by_email(db, email)
    if student is None or not student.is_active or not verify_password(password, student.password_hash):
        raise InvalidCredentialsError
    return update_student_last_login(db, student.student_id, datetime.now(timezone.utc))
