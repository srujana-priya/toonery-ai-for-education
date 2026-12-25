"""Phase 1 model coverage for global and student-generated lessons."""
from datetime import datetime, timezone
import unittest

from sqlalchemy import create_engine, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.database.models import Base, Lesson, Student


class LessonModelNullabilityTest(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")

        @event.listens_for(self.engine, "connect")
        def enable_foreign_keys(connection, _record):
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        now = datetime.now(timezone.utc)
        self.db.add(Student(
            student_id="STU_000001",
            name="Lesson Test Student",
            email="lesson-test@example.test",
            password_hash="test-hash",
            created_at=now,
            updated_at=now,
            is_active=True,
        ))
        self.db.commit()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def _lesson(self, lesson_id="LES_000001", **overrides):
        values = {
            "lesson_id": lesson_id,
            "learning_path_id": None,
            "student_id": "STU_000001",
            "topic": "Arrays",
            "level": 1,
            "title": "Arrays",
            "objective": "Understand arrays.",
            "original_input": "Arrays",
            "notes": None,
            "lesson_json": "{}",
            "status": "GENERATED",
            "created_at": datetime.now(timezone.utc),
            "updated_at": datetime.now(timezone.utc),
        }
        values.update(overrides)
        return Lesson(**values)

    def test_global_curriculum_lesson_persists_with_generated_fields_null(self):
        lesson = self._lesson(
            student_id=None,
            level=None,
            objective=None,
            original_input=None,
            notes=None,
            lesson_json=None,
            status=None,
        )
        self.db.add(lesson)
        self.db.commit()

        persisted = self.db.get(Lesson, "LES_000001")
        self.assertIsNone(persisted.student_id)
        self.assertIsNone(persisted.level)
        self.assertIsNone(persisted.objective)
        self.assertIsNone(persisted.original_input)
        self.assertIsNone(persisted.notes)
        self.assertIsNone(persisted.lesson_json)
        self.assertIsNone(persisted.status)

    def test_student_generated_lesson_accepts_all_contract_levels_and_statuses(self):
        number = 1
        for level in (1, 2, 3):
            for status in ("GENERATED", "FAILED"):
                lesson_id = f"LES_{number:06d}"
                self.db.add(self._lesson(lesson_id=lesson_id, level=level, status=status))
                number += 1
        self.db.commit()

        self.assertEqual(self.db.query(Lesson).count(), 6)

    def test_invalid_non_null_levels_are_rejected(self):
        for number, level in enumerate((0, 4), start=1):
            with self.subTest(level=level):
                self.db.add(self._lesson(lesson_id=f"LES_{100 + number:06d}", level=level))
                with self.assertRaises(IntegrityError):
                    self.db.flush()
                self.db.rollback()

    def test_invalid_non_null_status_is_rejected(self):
        self.db.add(self._lesson(lesson_id="LES_000200", status="READY"))
        with self.assertRaises(IntegrityError):
            self.db.flush()
        self.db.rollback()


class CurriculumSourceMigrationTest(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        @event.listens_for(self.engine, "connect")
        def enable_foreign_keys(connection, _record):
            connection.execute("PRAGMA foreign_keys=ON")
        with self.engine.begin() as connection:
            connection.exec_driver_sql("CREATE TABLE students (student_id VARCHAR PRIMARY KEY)")
            connection.exec_driver_sql("CREATE TABLE learning_paths (learning_path_id VARCHAR PRIMARY KEY)")
            connection.exec_driver_sql("""
                CREATE TABLE lessons (
                    lesson_id VARCHAR PRIMARY KEY,
                    learning_path_id VARCHAR REFERENCES learning_paths(learning_path_id),
                    student_id VARCHAR REFERENCES students(student_id),
                    topic VARCHAR NOT NULL,
                    level INTEGER CHECK (level IS NULL OR level IN (1,2,3)),
                    title VARCHAR NOT NULL,
                    objective TEXT,
                    original_input TEXT,
                    notes TEXT,
                    lesson_json TEXT,
                    status VARCHAR CHECK (status IS NULL OR status IN ('GENERATED','FAILED')),
                    created_at DATETIME NOT NULL,
                    updated_at DATETIME NOT NULL
                )
            """)
            connection.exec_driver_sql("INSERT INTO students VALUES ('STU_000001')")
            connection.exec_driver_sql("INSERT INTO learning_paths VALUES ('LP_000001')")
            connection.exec_driver_sql("""
                INSERT INTO lessons VALUES
                ('LES_000001','LP_000001',NULL,'Stack',NULL,'Stack',NULL,NULL,NULL,NULL,NULL,'2026-01-01','2026-01-01'),
                ('LES_000002',NULL,'STU_000001','Arrays',1,'Arrays','obj','input',NULL,'{}','GENERATED','2026-01-02','2026-01-02')
            """)

    def tearDown(self):
        self.engine.dispose()

    def test_additive_migration_is_idempotent_and_preserves_existing_rows(self):
        from backend.database.database import _upgrade_curriculum_source_schema

        _upgrade_curriculum_source_schema(self.engine)
        _upgrade_curriculum_source_schema(self.engine)
        with self.engine.connect() as connection:
            rows = connection.exec_driver_sql(
                "SELECT lesson_id, student_id, topic, level, lesson_json, source_curriculum_lesson_id "
                "FROM lessons ORDER BY lesson_id"
            ).all()
            self.assertEqual(rows, [
                ("LES_000001", None, "Stack", None, None, None),
                ("LES_000002", "STU_000001", "Arrays", 1, "{}", None),
            ])
            self.assertEqual(connection.exec_driver_sql("PRAGMA foreign_key_check").all(), [])
            source_fk = [row for row in connection.exec_driver_sql("PRAGMA foreign_key_list(lessons)")
                         if row[3] == "source_curriculum_lesson_id"]
            self.assertEqual([(row[2], row[4]) for row in source_fk], [("lessons", "lesson_id")])
            index = next(row for row in connection.exec_driver_sql("PRAGMA index_list('lessons')")
                         if row[1] == "uq_lesson_student_source_level")
            self.assertEqual(index[2], 1)
            self.assertEqual(index[4], 1)

    def test_partial_unique_index_rejects_duplicate_student_source_level(self):
        from backend.database.database import _upgrade_curriculum_source_schema
        from sqlalchemy.exc import IntegrityError

        _upgrade_curriculum_source_schema(self.engine)
        with self.engine.begin() as connection:
            values = ("STU_000001", 1, "Derived", "{}", "GENERATED", "2026-01-03", "2026-01-03")
            connection.exec_driver_sql(
                "INSERT INTO lessons (lesson_id,student_id,source_curriculum_lesson_id,topic,level,title,lesson_json,status,created_at,updated_at) "
                "VALUES ('LES_000003',?,'LES_000001','Stack',?,?,?, ?,?,?)",
                (values[0], values[1], values[2], values[3], values[4], values[5], values[6]),
            )
        with self.assertRaises(IntegrityError):
            with self.engine.begin() as connection:
                connection.exec_driver_sql(
                    "INSERT INTO lessons (lesson_id,student_id,source_curriculum_lesson_id,topic,level,title,lesson_json,status,created_at,updated_at) "
                    "VALUES ('LES_000004','STU_000001','LES_000001','Stack',1,'Derived 2','{}','GENERATED','2026-01-04','2026-01-04')"
                )

    def test_unique_index_migration_rolls_back_if_existing_pairs_conflict(self):
        from backend.database.database import _upgrade_curriculum_source_schema
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "ALTER TABLE lessons ADD COLUMN source_curriculum_lesson_id VARCHAR REFERENCES lessons(lesson_id)"
            )
            connection.exec_driver_sql(
                "INSERT INTO lessons (lesson_id,student_id,source_curriculum_lesson_id,topic,level,title,lesson_json,status,created_at,updated_at) "
                "VALUES ('LES_000003','STU_000001','LES_000001','Stack',1,'Derived','{}','GENERATED','2026-01-03','2026-01-03')"
            )
            connection.exec_driver_sql(
                "INSERT INTO lessons (lesson_id,student_id,source_curriculum_lesson_id,topic,level,title,lesson_json,status,created_at,updated_at) "
                "VALUES ('LES_000004','STU_000001','LES_000001','Stack',1,'Derived duplicate','{}','GENERATED','2026-01-04','2026-01-04')"
            )
        with self.assertRaises(RuntimeError):
            _upgrade_curriculum_source_schema(self.engine)
        with self.engine.connect() as connection:
            self.assertEqual(connection.exec_driver_sql("SELECT COUNT(*) FROM lessons").scalar_one(), 4)
            self.assertNotIn("uq_lesson_student_source_level", {
                row[1] for row in connection.exec_driver_sql("PRAGMA index_list('lessons')")
            })


if __name__ == "__main__":
    unittest.main()
