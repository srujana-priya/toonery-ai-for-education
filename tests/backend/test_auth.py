"""Isolated integration coverage for the Phase 2 authentication contract."""
import os
import tempfile
import unittest
import gc
from pathlib import Path
from unittest.mock import patch

import httpx
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session


class AuthenticationIntegrationTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.previous = {key: os.environ.get(key) for key in ("WH_DATABASE_PATH", "WH_GENERATED_ROOT", "WH_SESSION_SECRET")}
        os.environ["WH_DATABASE_PATH"] = str(Path(self.temp_dir.name) / "auth.db")
        os.environ["WH_GENERATED_ROOT"] = str(Path(self.temp_dir.name) / "generated")
        os.environ["WH_SESSION_SECRET"] = "phase2-test-session-secret"
        from backend.config.settings import get_settings
        from backend.database.database import get_engine, _get_session_factory
        get_settings.cache_clear()
        _get_session_factory.cache_clear()
        if get_engine.cache_info().currsize:
            get_engine().dispose()
        get_engine.cache_clear()
        from backend.main import app
        self.app = app
        self.lifespan = app.router.lifespan_context(app)
        await self.lifespan.__aenter__()
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        self.client = httpx.AsyncClient(transport=transport, base_url="http://testserver")

    async def asyncTearDown(self):
        await self.client.aclose()
        await self.lifespan.__aexit__(None, None, None)
        from backend.config.settings import get_settings
        from backend.database.database import get_engine, _get_session_factory
        _get_session_factory.cache_clear()
        if get_engine.cache_info().currsize:
            get_engine().dispose(close=True)
        get_engine.cache_clear()
        get_settings.cache_clear()
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        gc.collect()
        self.temp_dir.cleanup()

    async def _register(self, email="learner@example.test", password="correct horse battery staple"):
        response = await self.client.post("/auth/register", json={"name": "Test Learner", "email": email, "password": password})
        self.assertEqual(response.status_code, 201, response.text)
        self.assertTrue(response.json()["success"])
        self.assertNotIn("password_hash", response.text)
        return response.json()["data"]

    def _student(self, student_id):
        from backend.database.database import get_db_session
        from backend.database.repositories import get_student
        db = get_db_session()
        try:
            return get_student(db, student_id)
        finally:
            db.close()

    async def test_registration_stores_only_canonical_pbkdf2_hash(self):
        profile = await self._register()
        self.assertRegex(profile["student_id"], r"^STU_[0-9]{6}$")
        self.assertEqual(profile["student_id"], "STU_000001")
        student = self._student(profile["student_id"])
        self.assertNotEqual(student.password_hash, "correct horse battery staple")
        scheme, iterations, salt_text, key_text = student.password_hash.split("$")
        import base64
        self.assertEqual(scheme, "pbkdf2_sha256")
        self.assertEqual(iterations, "600000")
        self.assertEqual(len(base64.b64decode(salt_text, validate=True)), 16)
        self.assertEqual(len(base64.b64decode(key_text, validate=True)), 32)
        from backend.services.auth_service import verify_password
        self.assertTrue(verify_password("correct horse battery staple", student.password_hash))
        self.assertFalse(verify_password("wrong password", student.password_hash))

    async def test_duplicate_registration_is_rejected_without_second_student(self):
        await self._register()
        response = await self.client.post("/auth/register", json={"name": "Other", "email": "learner@example.test", "password": "another password"})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "EMAIL_ALREADY_EXISTS")
        from backend.database.database import get_db_session
        from sqlalchemy import select, func
        from backend.database.models import Student
        db = get_db_session()
        try:
            self.assertEqual(db.scalar(select(func.count()).select_from(Student)), 1)
        finally:
            db.close()

    async def test_login_commits_last_login_then_creates_usable_session(self):
        profile = await self._register()
        response = await self.client.post("/auth/login", json={"email": "learner@example.test", "password": "correct horse battery staple"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["success"])
        self.assertEqual(response.json()["data"]["student_id"], profile["student_id"])
        self.assertNotIn("password_hash", response.text)
        self.assertIsNotNone(self.client.cookies.get("wh_session"))
        student = self._student(profile["student_id"])
        self.assertIsNotNone(student.last_login_at)
        self.assertEqual(student.last_login_at.utcoffset().total_seconds(), 0)
        me = await self.client.get("/students/me")
        self.assertEqual(me.status_code, 200, me.text)
        self.assertEqual(me.json()["data"]["student_id"], profile["student_id"])
        self.assertNotIn("password_hash", me.text)

    async def test_failed_login_credentials_do_not_authenticate(self):
        await self._register()
        for email, password in (("learner@example.test", "wrong password"), ("missing@example.test", "anything")):
            response = await self.client.post("/auth/login", json={"email": email, "password": password})
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.json()["error"]["code"], "INVALID_CREDENTIALS")
            me = await self.client.get("/students/me")
            self.assertEqual(me.status_code, 401)
            self.assertEqual(me.json()["error"]["code"], "UNAUTHORIZED")

    async def test_login_commit_failure_never_creates_authenticated_session(self):
        await self._register()
        with patch.object(Session, "commit", side_effect=OperationalError("COMMIT", {}, RuntimeError("disk error"))):
            response = await self.client.post("/auth/login", json={"email": "learner@example.test", "password": "correct horse battery staple"})
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["error"]["code"], "DATABASE_ERROR")
        me = await self.client.get("/students/me")
        self.assertEqual(me.status_code, 401)

    async def test_inactive_student_cannot_login_or_reuse_protected_session(self):
        profile = await self._register()
        login = await self.client.post("/auth/login", json={"email": "learner@example.test", "password": "correct horse battery staple"})
        self.assertEqual(login.status_code, 200)
        from backend.database.database import get_db_session
        from backend.database.repositories import get_student
        db = get_db_session()
        try:
            student = get_student(db, profile["student_id"])
            student.is_active = False
            db.commit()
        finally:
            db.close()
        me = await self.client.get("/students/me")
        self.assertEqual(me.status_code, 401)
        inactive_login = await self.client.post("/auth/login", json={"email": "learner@example.test", "password": "correct horse battery staple"})
        self.assertEqual(inactive_login.status_code, 401)
        self.assertEqual(inactive_login.json()["error"]["code"], "INVALID_CREDENTIALS")

    async def test_logout_invalidates_session_and_me_needs_no_student_id(self):
        await self._register()
        self.assertEqual((await self.client.get("/students/me")).status_code, 401)
        await self.client.post("/auth/login", json={"email": "learner@example.test", "password": "correct horse battery staple"})
        self.assertEqual((await self.client.get("/students/me")).status_code, 200)
        response = await self.client.post("/auth/logout")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["data"]["message"], "Logged out successfully.")
        me = await self.client.get("/students/me")
        self.assertEqual(me.status_code, 401)
        self.assertNotIn("password_hash", me.text)

    async def test_invalid_registration_input_uses_standard_error_envelope(self):
        response = await self.client.post("/auth/register", json={"name": " ", "email": "bad", "password": "pw"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "INVALID_INPUT")
        self.assertIsNone(response.json()["data"])
        self.assertFalse(response.json()["success"])


if __name__ == "__main__":
    unittest.main()
