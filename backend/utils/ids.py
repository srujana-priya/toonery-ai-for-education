"""Persistent, process-safe canonical ID allocation."""
from __future__ import annotations
import json
import os
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from backend.config.settings import get_settings

_ENTITIES = {
    "student": ("STU", "students", "student_id"), "course": ("CRS", "courses", "course_id"),
    "learning_path": ("LP", "learning_paths", "learning_path_id"), "learning_path_item": ("LPI", "learning_path_items", "learning_path_item_id"),
    "lesson": ("LES", "lessons", "lesson_id"), "concept": ("CON", "concepts", "concept_id"),
    "relationship": ("REL", "concept_relationships", "relationship_id"), "knowledge": ("KNO", "knowledge", "knowledge_id"),
    "progress": ("PRG", "lesson_progress", "lesson_progress_id"), "video_plan": ("VPL", "video_plans", "video_plan_id"),
    "video_scene": ("SCN", "video_scenes", "scene_id"), "generation_job": ("JOB", "generation_jobs", "generation_job_id"),
    "asset": ("AST", "generated_assets", "asset_id"), "assessment": ("ASM", "assessments", "assessment_id"),
    "question": ("QUE", "assessment_questions", "question_id"), "attempt": ("ATT", "assessment_attempts", "attempt_id"),
    "answer": ("ANS", "assessment_answers", "answer_id"), "recommendation": ("REC", "recommendations", "recommendation_id"),
    "history": ("HIS", "learning_history", "history_id"),
}

@contextmanager
def _locked(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0); msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try: yield
        finally:
            if os.name == "nt":
                lock.seek(0); msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else: fcntl.flock(lock.fileno(), fcntl.LOCK_UN)

def _generate(entity: str) -> str:
    prefix, table, pk = _ENTITIES[entity]
    db_path = get_settings().database_path
    state_path = db_path.parent / f".{db_path.name}.id_counters.json"
    lock_path = db_path.parent / f".{db_path.name}.id_counters.lock"
    with _locked(lock_path):
        try:
            state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
            if not isinstance(state, dict): state = {}
        except (OSError, json.JSONDecodeError): state = {}
        current = int(state.get(entity, 0))
        if db_path.exists():
            try:
                with sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True) as conn:
                    exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
                    if exists:
                        row = conn.execute(f'SELECT MAX(CAST(substr("{pk}", {len(prefix)+2}) AS INTEGER)) FROM "{table}" WHERE "{pk}" GLOB ?', (f"{prefix}_[0-9]?????",)).fetchone()
                        current = max(current, int(row[0] or 0))
            except sqlite3.Error: pass
        if current >= 999999: raise OverflowError(f"ID sequence exhausted for {prefix}")
        number = current + 1
        state[entity] = number
        # The cross-process lock protects this small state write, including on Windows
        # where replace can fail under restrictive directory ACLs.
        with state_path.open("w", encoding="utf-8") as counter_file:
            json.dump(state, counter_file, sort_keys=True)
            counter_file.flush()
            os.fsync(counter_file.fileno())
        return f"{prefix}_{number:06d}"

def generate_student_id() -> str: return _generate("student")
def generate_course_id() -> str: return _generate("course")
def generate_learning_path_id() -> str: return _generate("learning_path")
def generate_learning_path_item_id() -> str: return _generate("learning_path_item")
def generate_lesson_id() -> str: return _generate("lesson")
def generate_concept_id() -> str: return _generate("concept")
def generate_relationship_id() -> str: return _generate("relationship")
def generate_knowledge_id() -> str: return _generate("knowledge")
def generate_progress_id() -> str: return _generate("progress")
def generate_video_plan_id() -> str: return _generate("video_plan")
def generate_video_scene_id() -> str: return _generate("video_scene")
def generate_generation_job_id() -> str: return _generate("generation_job")
def generate_asset_id() -> str: return _generate("asset")
def generate_assessment_id() -> str: return _generate("assessment")
def generate_question_id() -> str: return _generate("question")
def generate_attempt_id() -> str: return _generate("attempt")
def generate_answer_id() -> str: return _generate("answer")
def generate_recommendation_id() -> str: return _generate("recommendation")
def generate_history_id() -> str: return _generate("history")
