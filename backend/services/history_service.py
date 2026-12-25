"""Read-only, authenticated learning-history projection."""
from __future__ import annotations

import json
from datetime import timezone

from sqlalchemy.orm import Session

from backend.database import repositories
from backend.utils.validators import validate_identifier


class HistoryError(Exception):
    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code


def get_student_history(db: Session, student_id: str, *, limit: int = 20, offset: int = 0) -> dict:
    try:
        validate_identifier(student_id, "STU")
    except (TypeError, ValueError):
        raise HistoryError(400, "INVALID_INPUT", "A valid student ID is required.") from None
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise HistoryError(400, "INVALID_INPUT", "History limit must be between 1 and 100.")
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise HistoryError(400, "INVALID_INPUT", "History offset must be zero or greater.")
    rows, total = repositories.get_student_history_page(db, student_id, limit, offset)
    events = []
    for row in rows:
        try:
            details = json.loads(row.metadata_json)
        except (TypeError, json.JSONDecodeError):
            details = {}
        if not isinstance(details, dict):
            details = {}
        timestamp = row.created_at
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        events.append({
            "history_id": row.history_id,
            "activity_type": row.event_type,
            "entity_type": row.entity_type,
            "entity_id": row.entity_id,
            "details": details,
            "created_at": timestamp.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        })
    return {
        "events": events,
        "pagination": {"limit": limit, "offset": offset, "total": total, "has_more": offset + len(events) < total},
    }
