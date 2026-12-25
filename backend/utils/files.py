"""Safe canonical paths for generated WH student and lesson files."""
from pathlib import Path
import re
from backend.config.settings import get_settings

def _inside(path: Path) -> Path:
    root = get_settings().generated_root.resolve()
    resolved = path.resolve()
    if resolved != root and root not in resolved.parents:
        raise ValueError("Generated path escapes configured output directory")
    return resolved

def get_student_directory(student_id: str) -> Path:
    if not re.fullmatch(r"STU_[0-9]{6}", student_id): raise ValueError("Invalid student ID")
    return _inside(get_settings().generated_root / "students" / student_id)

def get_lesson_directory(student_id: str, lesson_id: str) -> Path:
    if not re.fullmatch(r"LES_[0-9]{6}", lesson_id): raise ValueError("Invalid lesson ID")
    return _inside(get_student_directory(student_id) / "lessons" / lesson_id)

def ensure_lesson_directories(student_id: str, lesson_id: str) -> Path:
    base = get_lesson_directory(student_id, lesson_id)
    for relative in (Path(""), Path("scenes")):
        _inside(base / relative).mkdir(parents=True, exist_ok=True)
    return base

def get_scene_directory(student_id: str, lesson_id: str, sequence_number: int) -> Path:
    if not isinstance(sequence_number, int) or isinstance(sequence_number, bool) or sequence_number < 1: raise ValueError("sequence_number must be a positive integer")
    return _inside(get_lesson_directory(student_id, lesson_id) / "scenes" / f"scene_{sequence_number:06d}")

def get_lesson_file_path(student_id: str, lesson_id: str, filename: str) -> Path:
    if filename not in {"input.json", "lesson.json", "video_plan.json"}:
        raise ValueError("Unsupported canonical lesson filename")
    return _inside(get_lesson_directory(student_id, lesson_id) / filename)

def get_scene_file_path(student_id: str, lesson_id: str, sequence_number: int, extension: str) -> Path:
    if extension not in {"mp4", "wav", "srt"}:
        raise ValueError("Unsupported canonical scene asset extension")
    return _inside(get_scene_directory(student_id, lesson_id, sequence_number) / f"scene_{sequence_number:06d}.{extension}")

def get_final_video_path(student_id: str, lesson_id: str) -> Path:
    return _inside(get_lesson_directory(student_id, lesson_id) / "final_video.mp4")

def project_relative_path(path: str | Path) -> str:
    target = Path(path).resolve()
    try: return target.relative_to(get_settings().project_root.resolve()).as_posix()
    except ValueError as exc: raise ValueError("Path is outside the WH project root") from exc

def resolve_project_path(relative_path: str) -> Path:
    path = Path(relative_path)
    if path.is_absolute(): raise ValueError("Expected a project-relative path")
    root = get_settings().project_root.resolve()
    target = (root / path).resolve()
    if target != root and root not in target.parents:
        raise ValueError("Project-relative path escapes the WH project root")
    return target

def file_exists(path: str | Path) -> bool: return Path(path).is_file()
def get_file_size(path: str | Path) -> int: return Path(path).stat().st_size
