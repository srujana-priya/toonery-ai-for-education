"""Shared contract validators without persistence or application policy."""
import math
import re
from typing import Iterable

_ID = re.compile(r"^[A-Z]{2,3}_[0-9]{6}$")
LEVELS = frozenset({1, 2, 3})
LESSON_STATUSES = frozenset({"GENERATED", "FAILED"})

def validate_identifier(value: str, prefix: str | None = None) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value): raise ValueError("Invalid canonical identifier")
    if prefix is not None and not value.startswith(prefix + "_"): raise ValueError(f"Identifier must use prefix {prefix}")
    return value

def validate_range(value: float, minimum: float, maximum: float, field_name: str = "value") -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not minimum <= value <= maximum: raise ValueError(f"{field_name} must be between {minimum} and {maximum}")
    return value

def validate_level(level: int) -> int:
    if isinstance(level, bool) or level not in LEVELS: raise ValueError("level must be 1, 2, or 3")
    return level

def validate_status(status: str, allowed: Iterable[str]) -> str:
    if status not in allowed: raise ValueError("Unsupported status")
    return status

def require_non_empty(value: str, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip(): raise ValueError(f"{field_name} is required")
    return value

def require_fields(data: dict, fields: Iterable[str]) -> dict:
    missing = [field for field in fields if field not in data or data[field] is None]
    if missing: raise ValueError("Missing required fields: " + ", ".join(missing))
    return data

def validate_json_value(value):
    from backend.utils.json_utils import validate_json_compatible
    return validate_json_compatible(value)

def validate_project_path(path: str) -> str:
    from backend.utils.files import resolve_project_path, project_relative_path
    return project_relative_path(resolve_project_path(path))
