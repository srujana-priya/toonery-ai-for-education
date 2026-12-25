"""Deterministic mastery calculations for persisted assessment evidence."""
from __future__ import annotations

import math


def _unit_interval(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 1:
        raise ValueError(f"{name} must be a finite number between 0 and 1.")
    return float(value)


def calculate_mastery(old_mastery: float, evidence: float) -> float:
    """Apply the canonical 40% prior / 60% new evidence update."""
    old = _unit_interval(old_mastery, "old_mastery")
    new = _unit_interval(evidence, "evidence")
    return old * 0.4 + new * 0.6


def get_mastery_status(mastery_score: float) -> str:
    score = _unit_interval(mastery_score, "mastery_score")
    if score < 0.25:
        return "UNKNOWN"
    if score < 0.50:
        return "WEAK"
    if score < 0.75:
        return "DEVELOPING"
    if score < 0.90:
        return "STRONG"
    return "MASTERED"
