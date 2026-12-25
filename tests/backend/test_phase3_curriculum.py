"""Phase 3 curriculum API, initialization, and legacy schema coverage."""
import gc
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import httpx
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import Session

from backend.database.models import Base, Lesson


EXPECTED_TOPICS = (
    "Introduction to Data Structures", "Arrays", "Linked Lists", "Singly Linked List",
    "Doubly Linked List", "Circular Linked List", "Stack", "Stack Operations: Push, Pop, Peek",
    "Stack Implementation Using Arrays", "Stack Implementation Using Linked Lists", "Stack Applications",
    "Queue", "Queue Operations: Enqueue and Dequeue", "Queue Implementation Using Arrays",
    "Queue Implementation Using Linked Lists", "Circular Queue", "Priority Queue", "Queue Applications",
    "Trees", "Tree Terminology and Basics", "Binary Trees", "Binary Tree Representation",
    "Binary Tree Traversal Concepts", "Binary Search Tree", "BST Search", "BST Insertion",
    "BST Deletion", "BST Complexity", "Binary Tree vs Binary Search Tree", "Tree Traversals",
    "BFS / Level Order Traversal", "DFS Traversal", "Inorder Traversal", "Preorder Traversal",
    "Postorder Traversal", "Recursive vs Iterative Traversal", "AVL Trees", "Balance Factor",
    "LL Rotation", "RR Rotation", "LR Rotation", "RL Rotation", "AVL Insertion", "AVL Complexity",
    "Heaps", "Min Heap", "Max Heap", "Heapify", "Heap-Based Priority Queue", "Heap Complexity",
    "Graphs", "Directed and Undirected Graphs", "Weighted and Unweighted Graphs",
    "Graph Representation", "Adjacency Matrix", "Adjacency List", "Graph BFS", "Graph DFS",
    "Hashing", "Hash Functions and Hash Tables", "Collision Handling", "Separate Chaining",
    "Open Addressing", "Hashing Complexity",
)


class PhaseThreeCurriculumTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.previous = {
            key: os.environ.get(key)
            for key in ("WH_DATABASE_PATH", "WH_GENERATED_ROOT", "WH_SESSION_SECRET")
        }
        os.environ["WH_DATABASE_PATH"] = str(Path(self.temp_dir.name) / "phase3.db")
        os.environ["WH_GENERATED_ROOT"] = str(Path(self.temp_dir.name) / "generated")
        os.environ["WH_SESSION_SECRET"] = "phase3-test-session-secret"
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
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
            base_url="http://testserver",
        )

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

    async def test_default_curriculum_is_complete_ordered_global_and_idempotent(self):
        from backend.database.database import get_db_session
        from backend.database.models import Course, LearningPath, LearningPathItem, Lesson
        from backend.services.curriculum_service import initialize_default_curriculum

        db = get_db_session()
        try:
            before = (
                db.query(Course).count(), db.query(LearningPath).count(),
                db.query(Lesson).count(), db.query(LearningPathItem).count(),
            )
            initialize_default_curriculum(db)
            db.commit()
            after = (
                db.query(Course).count(), db.query(LearningPath).count(),
                db.query(Lesson).count(), db.query(LearningPathItem).count(),
            )
            self.assertEqual(before, after)
            self.assertEqual(after, (1, 1, 64, 64))

            course = db.query(Course).one()
            self.assertEqual(course.title, "Data Structures")
            self.assertTrue(course.is_active)
            path = db.query(LearningPath).one()
            self.assertEqual(path.course_id, course.course_id)
            self.assertIsNone(path.student_id)
            self.assertEqual(path.path_type, "PREDEFINED")

            items = db.query(LearningPathItem).filter_by(
                learning_path_id=path.learning_path_id
            ).order_by(LearningPathItem.sequence_number).all()
            self.assertEqual([item.sequence_number for item in items], list(range(1, 65)))
            lessons = [db.get(Lesson, item.lesson_id) for item in items]
            self.assertEqual(tuple(lesson.topic for lesson in lessons), EXPECTED_TOPICS)
            for lesson in lessons:
                self.assertIsNone(lesson.student_id)
                self.assertIsNone(lesson.level)
                self.assertIsNone(lesson.objective)
                self.assertIsNone(lesson.original_input)
                self.assertIsNone(lesson.notes)
                self.assertIsNone(lesson.lesson_json)
                self.assertIsNone(lesson.status)

            initialize_default_curriculum(db)
            db.commit()
            self.assertEqual(db.query(Course).count(), 1)
            self.assertEqual(db.query(LearningPath).count(), 1)
            self.assertEqual(db.query(Lesson).count(), 64)
            self.assertEqual(db.query(LearningPathItem).count(), 64)

            course = db.query(Course).one()
            course.is_active = False
            course.description = "Deliberately inactive course"
            db.commit()
            initialize_default_curriculum(db)
            db.commit()
            self.assertFalse(course.is_active)
            self.assertEqual(course.description, "Deliberately inactive course")
            self.assertEqual(db.query(Course).count(), 1)
            self.assertEqual(db.query(LearningPath).count(), 1)
            self.assertEqual(db.query(Lesson).count(), 64)
            self.assertEqual(db.query(LearningPathItem).count(), 64)
        finally:
            db.close()

    async def test_course_path_and_global_lesson_routes_follow_access_contract(self):
        courses = await self.client.get("/courses")
        self.assertEqual(courses.status_code, 200, courses.text)
        course = courses.json()["data"]["courses"][0]
        self.assertEqual(course["title"], "Data Structures")
        self.assertTrue(course["is_active"])

        missing_course = await self.client.get("/courses/CRS_999999")
        self.assertEqual(missing_course.status_code, 404)
        self.assertEqual(missing_course.json()["error"]["code"], "COURSE_NOT_FOUND")
        course_detail = await self.client.get(f"/courses/{course['course_id']}")
        self.assertEqual(course_detail.status_code, 200, course_detail.text)

        path = course_detail.json()["data"]["learning_paths"][0]
        path_detail = await self.client.get(f"/learning-paths/{path['learning_path_id']}")
        self.assertEqual(path_detail.status_code, 200, path_detail.text)
        items = path_detail.json()["data"]["items"]
        self.assertEqual(len(items), 64)
        lesson_id = items[0]["lesson"]["lesson_id"]

        unauthenticated_lesson = await self.client.get(f"/lessons/{lesson_id}")
        self.assertEqual(unauthenticated_lesson.status_code, 401)
        self.assertEqual(unauthenticated_lesson.json()["error"]["code"], "UNAUTHORIZED")

        registration = await self.client.post(
            "/auth/register",
            json={"name": "Curriculum Student", "email": "curriculum@example.test", "password": "long enough password"},
        )
        self.assertEqual(registration.status_code, 201, registration.text)
        student_id = registration.json()["data"]["student_id"]
        login = await self.client.post(
            "/auth/login",
            json={"email": "curriculum@example.test", "password": "long enough password"},
        )
        self.assertEqual(login.status_code, 200, login.text)

        student_paths = await self.client.get(f"/students/{student_id}/learning-paths")
        self.assertEqual(student_paths.status_code, 200, student_paths.text)
        self.assertEqual(len(student_paths.json()["data"]["learning_paths"]), 1)
        lesson_response = await self.client.get(f"/lessons/{lesson_id}")
        self.assertEqual(lesson_response.status_code, 200, lesson_response.text)
        self.assertIsNone(lesson_response.json()["data"]["lesson"]["student_id"])
        self.assertIsNone(lesson_response.json()["data"]["lesson"]["lesson_json"])

        student_list = await self.client.get(f"/students/{student_id}/lessons")
        self.assertEqual(student_list.status_code, 200, student_list.text)
        self.assertEqual(student_list.json()["data"]["lessons"], [])
        forbidden_list = await self.client.get("/students/STU_999999/lessons")
        self.assertEqual(forbidden_list.status_code, 403)

    async def test_missing_learning_path_is_not_found(self):
        response = await self.client.get("/learning-paths/LP_999999")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"]["code"], "NOT_FOUND")

    async def test_student_owned_lesson_is_private_but_global_lesson_is_shared(self):
        from backend.database.database import get_db_session
        from backend.database.models import Lesson
        from backend.utils.ids import generate_lesson_id

        student_a_registration = await self.client.post(
            "/auth/register",
            json={"name": "Student A", "email": "student-a@example.test", "password": "long enough password"},
        )
        self.assertEqual(student_a_registration.status_code, 201, student_a_registration.text)
        student_a_id = student_a_registration.json()["data"]["student_id"]
        student_a_login = await self.client.post(
            "/auth/login",
            json={"email": "student-a@example.test", "password": "long enough password"},
        )
        self.assertEqual(student_a_login.status_code, 200, student_a_login.text)

        now = datetime.now(timezone.utc)
        db = get_db_session()
        try:
            private_lesson = Lesson(
                lesson_id=generate_lesson_id(),
                learning_path_id=None,
                student_id=student_a_id,
                topic="Private test lesson",
                level=2,
                title="Private test lesson",
                objective="Verify lesson ownership.",
                original_input="Explain the ownership rule.",
                notes=None,
                lesson_json="{}",
                status="GENERATED",
                created_at=now,
                updated_at=now,
            )
            db.add(private_lesson)
            db.commit()
            private_lesson_id = private_lesson.lesson_id
        finally:
            db.close()

        student_a_lesson = await self.client.get(f"/lessons/{private_lesson_id}")
        self.assertEqual(student_a_lesson.status_code, 200, student_a_lesson.text)
        self.assertEqual(student_a_lesson.json()["data"]["lesson"]["student_id"], student_a_id)

        student_b_client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app, raise_app_exceptions=False),
            base_url="http://testserver",
        )
        try:
            student_b_registration = await student_b_client.post(
                "/auth/register",
                json={"name": "Student B", "email": "student-b@example.test", "password": "long enough password"},
            )
            self.assertEqual(student_b_registration.status_code, 201, student_b_registration.text)
            student_b_login = await student_b_client.post(
                "/auth/login",
                json={"email": "student-b@example.test", "password": "long enough password"},
            )
            self.assertEqual(student_b_login.status_code, 200, student_b_login.text)

            denied = await student_b_client.get(f"/lessons/{private_lesson_id}")
            self.assertEqual(denied.status_code, 403, denied.text)
            self.assertEqual(
                denied.json(),
                {
                    "success": False,
                    "data": None,
                    "error": {
                        "code": "FORBIDDEN",
                        "message": "The requested lesson is not available.",
                    },
                },
            )

            global_lesson_id = None
            db = get_db_session()
            try:
                from backend.database.models import Course, LearningPath, LearningPathItem
                course = db.query(Course).filter_by(title="Data Structures").one()
                path = db.query(LearningPath).filter_by(course_id=course.course_id, path_type="PREDEFINED").one()
                item = db.query(LearningPathItem).filter_by(
                    learning_path_id=path.learning_path_id, sequence_number=1
                ).one()
                global_lesson_id = item.lesson_id
            finally:
                db.close()
            shared = await student_b_client.get(f"/lessons/{global_lesson_id}")
            self.assertEqual(shared.status_code, 200, shared.text)
            self.assertIsNone(shared.json()["data"]["lesson"]["student_id"])
        finally:
            await student_b_client.aclose()


class LegacyLessonSchemaMigrationTest(unittest.TestCase):
    def test_legacy_rebuild_preserves_rows_and_allows_global_null_fields(self):
        from backend.database.database import _upgrade_legacy_lesson_schema
        engine = create_engine("sqlite:///:memory:")
        try:
            for table in Base.metadata.sorted_tables:
                if table.name != "lessons":
                    table.create(engine)
            with engine.begin() as connection:
                connection.exec_driver_sql("""
                    CREATE TABLE lessons (
                        lesson_id VARCHAR NOT NULL PRIMARY KEY,
                        learning_path_id VARCHAR,
                        student_id VARCHAR NOT NULL,
                        topic VARCHAR NOT NULL,
                        level INTEGER NOT NULL CHECK (level IN (1,2,3)),
                        title VARCHAR NOT NULL,
                        objective TEXT NOT NULL,
                        original_input TEXT NOT NULL,
                        notes TEXT,
                        lesson_json TEXT NOT NULL,
                        status VARCHAR NOT NULL CHECK (status IN ('GENERATED','FAILED')),
                        created_at DATETIME NOT NULL,
                        updated_at DATETIME NOT NULL
                    )
                """)
                now = datetime.now(timezone.utc).isoformat()
                connection.exec_driver_sql(
                    "INSERT INTO students (student_id,name,email,password_hash,created_at,updated_at,is_active) VALUES (?,?,?,?,?,?,?)",
                    ("STU_000001", "Existing", "existing@example.test", "hash", now, now, 1),
                )
                connection.exec_driver_sql(
                    "INSERT INTO lessons VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    ("LES_000001", None, "STU_000001", "Legacy", 2, "Legacy", "Objective", "Input", None, "{}", "GENERATED", now, now),
                )

            _upgrade_legacy_lesson_schema(engine)
            columns = {column["name"]: column for column in inspect(engine).get_columns("lessons")}
            for name in ("student_id", "level", "objective", "original_input", "notes", "lesson_json", "status"):
                self.assertTrue(columns[name]["nullable"], name)
            with Session(engine) as db:
                existing = db.get(Lesson, "LES_000001")
                self.assertEqual(existing.topic, "Legacy")
                self.assertEqual(existing.student_id, "STU_000001")
                self.assertIsNone(existing.source_curriculum_lesson_id)
                db.add(Lesson(
                    lesson_id="LES_000002", learning_path_id=None, student_id=None,
                    topic="Global", level=None, title="Global", objective=None,
                    original_input=None, notes=None, lesson_json=None, status=None,
                    created_at=datetime.now(timezone.utc), updated_at=datetime.now(timezone.utc),
                ))
                db.commit()
            with engine.connect() as connection:
                self.assertEqual(connection.exec_driver_sql("PRAGMA foreign_key_check").all(), [])
                foreign_keys = connection.exec_driver_sql("PRAGMA foreign_key_list(lessons)").all()
                self.assertEqual({row[2] for row in foreign_keys}, {"students", "learning_paths", "lessons"})
        finally:
            engine.dispose()


if __name__ == "__main__":
    unittest.main()
