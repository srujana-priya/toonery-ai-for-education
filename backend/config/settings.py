"""Local V1 settings with environment and project-root .env configuration."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv


@dataclass(frozen=True, slots=True)
class Settings:
    project_root: Path
    database_path: Path
    generated_root: Path
    gemini_api_key: str | None = field(repr=False)
    gemini_api_key_2: str | None = field(repr=False)
    gemini_api_key_3: str | None = field(repr=False)
    gemini_model: str
    groq_api_key: str | None = field(repr=False)
    groq_api_key_2: str | None = field(repr=False)
    groq_api_key_3: str | None = field(repr=False)
    groq_api_key_4: str | None = field(repr=False)
    groq_api_key_5: str | None = field(repr=False)
    groq_model: str
    groq_base_url: str
    ffmpeg_path: str
    ffprobe_path: str
    manim_quality: str
    session_secret: str
    session_cookie_name: str


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    project_root = Path(__file__).resolve().parents[2]
    load_dotenv(dotenv_path=project_root / ".env", override=False)
    database_path = Path(os.environ.get("WH_DATABASE_PATH", project_root / "wh.db"))
    generated_root = Path(os.environ.get("WH_GENERATED_ROOT", project_root / "generated"))
    gemini_api_key = os.environ.get("GEMINI_API_KEY", "").strip() or None
    gemini_api_key_2 = os.environ.get("GEMINI_API_KEY_2", "").strip() or None
    gemini_api_key_3 = os.environ.get("GEMINI_API_KEY_3", "").strip() or None
    groq_api_key = os.environ.get("GROQ_API_KEY", "").strip() or None
    groq_api_key_2 = os.environ.get("GROQ_API_KEY_2", "").strip() or None
    groq_api_key_3 = os.environ.get("GROQ_API_KEY_3", "").strip() or None
    groq_api_key_4 = os.environ.get("GROQ_API_KEY_4", "").strip() or None
    groq_api_key_5 = os.environ.get("GROQ_API_KEY_5", "").strip() or None
    return Settings(
        project_root=project_root,
        database_path=database_path,
        generated_root=generated_root,
        gemini_api_key=gemini_api_key,
        gemini_api_key_2=gemini_api_key_2,
        gemini_api_key_3=gemini_api_key_3,
        gemini_model=os.environ.get("GEMINI_MODEL", "gemini-3.8-flash"),
        groq_api_key=groq_api_key,
        groq_api_key_2=groq_api_key_2,
        groq_api_key_3=groq_api_key_3,
        groq_api_key_4=groq_api_key_4,
        groq_api_key_5=groq_api_key_5,
        groq_model=os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b"),
        groq_base_url=os.environ.get("GROQ_BASE_URL", "https://api.groq.com/openai/v1").rstrip("/"),
        ffmpeg_path=os.environ.get("FFMPEG_PATH", "ffmpeg"),
        ffprobe_path=os.environ.get("FFPROBE_PATH", "ffprobe"),
        manim_quality=os.environ.get("MANIM_QUALITY", "medium_quality"),
        session_secret=os.environ.get("WH_SESSION_SECRET", "local-development-session-secret"),
        session_cookie_name="wh_session",
    )


def require_gemini_api_key() -> str:
    """Return the configured key or fail with a safe, actionable message."""
    api_key = get_settings().gemini_api_key
    if not api_key:
        raise RuntimeError(
            "Gemini API key is not configured. Set GEMINI_API_KEY in the project-root .env file or environment."
        )
    return api_key
