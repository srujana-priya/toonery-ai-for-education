"""Phase 1 foundation smoke test; uses only an isolated temporary database."""
import os
import tempfile
import unittest
import gc
from datetime import datetime, timezone
from pathlib import Path


class PhaseOneSmokeTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.previous_db = os.environ.get("WH_DATABASE_PATH")
        self.previous_generated = os.environ.get("WH_GENERATED_ROOT")
        os.environ["WH_DATABASE_PATH"] = str(Path(self.temp_dir.name) / "phase1.db")
        os.environ["WH_GENERATED_ROOT"] = str(Path(self.temp_dir.name) / "generated")
        from backend.config.settings import get_settings
        from backend.database.database import get_engine, _get_session_factory
        get_settings.cache_clear(); _get_session_factory.cache_clear()
        if get_engine.cache_info().currsize:
            get_engine().dispose()
        get_engine.cache_clear()

    def tearDown(self):
        from backend.config.settings import get_settings
        from backend.database.database import get_engine, _get_session_factory
        if get_engine.cache_info().currsize:
            get_engine().dispose()
        get_engine.cache_clear(); _get_session_factory.cache_clear(); get_settings.cache_clear()
        if self.previous_db is None: os.environ.pop("WH_DATABASE_PATH", None)
        else: os.environ["WH_DATABASE_PATH"] = self.previous_db
        if self.previous_generated is None: os.environ.pop("WH_GENERATED_ROOT", None)
        else: os.environ["WH_GENERATED_ROOT"] = self.previous_generated
        gc.collect()
        self.temp_dir.cleanup()

    def test_database_ids_and_student_repository(self):
        from sqlalchemy import inspect
        from backend.database.database import get_engine, get_db_session, init_database
        from backend.database.models import Student, Base
        from backend.database.repositories import create_student, get_student, get_student_by_email
        from backend.utils.ids import generate_student_id

        init_database()
        names = set(inspect(get_engine()).get_table_names())
        self.assertEqual(names, set(Base.metadata.tables))
        self.assertEqual(len(names), 20)
        student_id = generate_student_id()
        self.assertRegex(student_id, r"^STU_[0-9]{6}$")
        self.assertEqual(student_id, "STU_000001")
        now = datetime.now(timezone.utc)
        with get_db_session() as db:
            student = create_student(db, Student(student_id=student_id, name="Smoke Student", email="smoke@example.test", password_hash="test-hash", created_at=now, updated_at=now, is_active=True))
            db.commit()
            self.assertEqual(student.student_id, student_id)
            self.assertEqual(get_student(db, student_id).email, "smoke@example.test")
            self.assertEqual(get_student_by_email(db, "smoke@example.test").student_id, student_id)


if __name__ == "__main__":
    unittest.main()
