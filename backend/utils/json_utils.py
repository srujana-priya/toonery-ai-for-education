"""JSON serialization helpers for database TEXT columns and files."""
import json
from typing import Any

def validate_json_compatible(value: Any) -> Any:
    try: json.dumps(value, allow_nan=False)
    except (TypeError, ValueError) as exc: raise ValueError("Value is not valid JSON data") from exc
    return value

def serialize_json(value: Any) -> str:
    validate_json_compatible(value)
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)

def deserialize_json(value: str) -> Any:
    if not isinstance(value, str): raise ValueError("JSON input must be a string")
    try: return json.loads(value)
    except json.JSONDecodeError as exc: raise ValueError("Malformed JSON") from exc

def write_json(path, value: Any) -> None:
    from pathlib import Path
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(serialize_json(value), encoding="utf-8")

def read_json(path) -> Any:
    from pathlib import Path
    return deserialize_json(Path(path).read_text(encoding="utf-8"))
