"""Durable, append-only storage for sanitized video-planner diagnostics."""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


_DIAGNOSTIC_FILE = Path("diagnostics") / "video_planner_failures.jsonl"
_WRITE_LOCK = threading.Lock()

# These are the fields produced by video_planner._diagnostic_record. Keeping
# this boundary explicit prevents exception attributes or arbitrary provider
# data from reaching the durable diagnostic file.
_ATTEMPT_FIELDS = (
    "provider", "http_status", "category", "provider_code", "provider_message",
    "request_id", "failure_stage", "retryable", "fallback_attempted",
    "validation_issues",
)


def _copy_allowlisted_diagnostics(diagnostics: object) -> dict[str, Any] | None:
    if not isinstance(diagnostics, dict) or not isinstance(diagnostics.get("attempts"), list):
        return None

    attempts: list[dict[str, Any]] = []
    for attempt in diagnostics["attempts"]:
        if not isinstance(attempt, dict):
            continue
        # Preserve the original field order and attempt order. Fields are
        # already sanitized by the planner before they are attached to errors.
        attempts.append({key: attempt[key] for key in _ATTEMPT_FIELDS if key in attempt})
    return {
        "attempts": attempts,
        "fallback_attempted": bool(diagnostics.get("fallback_attempted", False)),
    }


def persist_video_planner_diagnostics(
    generation_job_id: str,
    diagnostics: object,
    *,
    generated_root: str | Path,
) -> Path | None:
    """Append one sanitized planner-failure record below the configured root.

    The caller supplies the root resolved by application settings. Failures are
    intentionally raised to the caller, which must treat persistence as
    best-effort and continue recording the normal public job failure.
    """
    safe_diagnostics = _copy_allowlisted_diagnostics(diagnostics)
    if safe_diagnostics is None:
        return None

    attempts = safe_diagnostics["attempts"]
    final_category = None
    if attempts:
        last_category = attempts[-1].get("category")
        if isinstance(last_category, str):
            final_category = last_category[:80]

    record = {
        "job_id": generation_job_id,
        "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "planner_diagnostics": safe_diagnostics,
    }
    if final_category is not None:
        record["final_planner_failure_category"] = final_category

    target = Path(generated_root) / _DIAGNOSTIC_FILE
    encoded = (json.dumps(record, ensure_ascii=True, separators=(",", ":")) + "\n").encode("utf-8")
    with _WRITE_LOCK:
        target.parent.mkdir(parents=True, exist_ok=True)
        # Append mode plus a process-local lock makes concurrent worker-thread
        # writes serialized. Flush and fsync make completed records readable
        # after the backend process exits.
        with target.open("ab") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
    return target
