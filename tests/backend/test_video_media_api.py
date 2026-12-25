"""Protected browser playback/subtitle API tests; no media pipeline is invoked."""
import tempfile
import unittest
import asyncio
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.api.dependencies import get_current_student_id, get_db
from backend.database.models import Base, GeneratedAsset, GenerationJob, Lesson, Student, VideoPlan, VideoScene
from backend.main import create_app


class InProcessApiClient:
    """ASGI transport avoids Windows TestClient's blocking socket-pair portal."""
    def __init__(self, app):
        self.app = app

    def _request(self, method, path):
        async def send():
            transport = httpx.ASGITransport(app=self.app)
            async with httpx.AsyncClient(transport=transport, base_url="http://wh.test") as client:
                return await client.request(method, path)
        with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
            return runner.run(send())

    def get(self, path):
        return self._request("GET", path)

    def close(self):
        return None


class VideoMediaApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(
            prefix="wh-video-api-", dir=Path(__file__).resolve().parents[2] / "test-output"
        )
        self.root = Path(self.temp.name)
        self.video_path = self.root / "final_video.mp4"
        self.subtitle_path = self.root / "scene_000001.srt"
        self.video_path.write_bytes(b"test-only-video-content")
        self.subtitle_path.write_text(
            "1\n00:00:00,000 --> 00:00:01,000\nA stack stores items.\n", encoding="utf-8"
        )
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine, expire_on_commit=False)
        now = datetime.now(timezone.utc)
        self.db.add_all([
            Student(student_id="STU_000001", name="A", email="a@test.invalid", password_hash="x", is_active=True, created_at=now, updated_at=now),
            Student(student_id="STU_000002", name="B", email="b@test.invalid", password_hash="x", is_active=True, created_at=now, updated_at=now),
            Lesson(lesson_id="LES_000001", student_id="STU_000001", learning_path_id=None, topic="Stack", level=1, title="Stack", objective="Explain a stack", original_input="", notes=None, lesson_json="{}", status="GENERATED", created_at=now, updated_at=now),
            VideoPlan(video_plan_id="VPL_000001", lesson_id="LES_000001", student_id="STU_000001", plan_json="{}", status="VALIDATED", created_at=now, updated_at=now),
            VideoScene(scene_id="SCN_000001", video_plan_id="VPL_000001", lesson_id="LES_000001", sequence_number=1, purpose="Explain", narration="A stack stores items.", visual_json="[]", target_duration=1.0, transitions_json="{}", emphasis_json="{}", actual_duration=1.0, status="SYNCHRONIZED", created_at=now, updated_at=now),
            GenerationJob(generation_job_id="JOB_000001", student_id="STU_000001", lesson_id="LES_000001", video_plan_id="VPL_000001", requested_level=1, job_type="VIDEO", status="COMPLETED", progress_percent=100, error_message=None, started_at=now, completed_at=now, created_at=now, updated_at=now),
            GeneratedAsset(asset_id="AST_000001", student_id="STU_000001", lesson_id="LES_000001", video_plan_id="VPL_000001", scene_id=None, asset_type="FINAL_VIDEO", file_path="final_video.mp4", file_size=self.video_path.stat().st_size, created_at=now),
            GeneratedAsset(asset_id="AST_000002", student_id="STU_000001", lesson_id="LES_000001", video_plan_id="VPL_000001", scene_id="SCN_000001", asset_type="SUBTITLE", file_path="scene_000001.srt", file_size=self.subtitle_path.stat().st_size, created_at=now),
        ])
        self.db.commit()
        self.student_id = "STU_000001"
        with patch("backend.config.settings.load_dotenv", return_value=False):
            self.app = create_app()

        def override_db():
            yield self.db

        self.app.dependency_overrides[get_db] = override_db
        def override_student():
            if self.student_id is None:
                raise HTTPException(status_code=401, detail={"code": "UNAUTHORIZED", "message": "Authentication is required."})
            return self.student_id

        self.app.dependency_overrides[get_current_student_id] = override_student
        self.client = InProcessApiClient(self.app)
        self.path_patches = [
            patch("backend.api.videos.get_final_video_path", side_effect=lambda *_: self.video_path),
            patch("backend.api.videos.get_scene_file_path", side_effect=lambda *_: self.subtitle_path),
            patch("backend.api.videos.project_relative_path", side_effect=lambda path: Path(path).name),
            patch("backend.api.videos.resolve_project_path", side_effect=lambda name: self.root / name),
        ]
        for item in self.path_patches:
            item.start()

    def _yield_db(self):
        yield self.db

    def tearDown(self):
        for item in self.path_patches:
            item.stop()
        self.client.close()
        self.app.dependency_overrides.clear()
        self.db.close()
        Base.metadata.drop_all(self.engine)
        self.engine.dispose()
        self.temp.cleanup()

    def test_completed_status_and_media_are_available_only_for_owner(self):
        status = self.client.get("/lessons/LES_000001/video")
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.json()["data"], {
            "generation_job_id": "JOB_000001", "status": "COMPLETED", "final_video_path": "final_video.mp4"
        })
        media = self.client.get("/lessons/LES_000001/video/media")
        self.assertEqual(media.status_code, 200)
        self.assertEqual(media.headers["content-type"], "video/mp4")
        self.assertEqual(media.content, self.video_path.read_bytes())
        self.student_id = "STU_000002"
        self.assertEqual(self.client.get("/lessons/LES_000001/video").status_code, 403)
        self.assertEqual(self.client.get("/lessons/LES_000001/video/media").status_code, 403)

    def test_subtitles_are_combined_and_downloadable_for_owner(self):
        response = self.client.get("/lessons/LES_000001/video/subtitles")
        self.assertEqual(response.status_code, 200)
        self.assertIn("application/x-subrip", response.headers["content-type"])
        self.assertIn("A stack stores items.", response.text)
        self.assertIn('attachment; filename="lesson-subtitles.srt"', response.headers["content-disposition"])
        self.student_id = "STU_000002"
        self.assertEqual(self.client.get("/lessons/LES_000001/video/subtitles").status_code, 403)

    def test_incomplete_video_is_not_served(self):
        job = self.db.get(GenerationJob, "JOB_000001")
        job.status = "ASSEMBLING"
        self.db.commit()
        response = self.client.get("/lessons/LES_000001/video/media")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "VIDEO_NOT_READY")

    def test_playback_and_subtitles_require_authentication(self):
        self.student_id = None
        for route in ("media", "subtitles"):
            response = self.client.get(f"/lessons/LES_000001/video/{route}")
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.json()["error"]["code"], "UNAUTHORIZED")


if __name__ == "__main__":
    unittest.main()
