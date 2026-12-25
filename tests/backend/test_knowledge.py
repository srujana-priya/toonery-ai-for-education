"""Mastery calculations and authenticated, student-scoped knowledge graph tests."""
from __future__ import annotations

import gc
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import httpx
from sqlalchemy.exc import IntegrityError


class MasteryEngineTests(unittest.TestCase):
    def test_existing_knowledge_schema_supports_persisted_mastery_without_migration(self):
        from sqlalchemy import create_engine, inspect
        from backend.database.models import Base
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        inspector = inspect(engine)
        self.assertIn("knowledge", inspector.get_table_names())
        self.assertTrue(any(set(item["column_names"]) == {"student_id", "concept_id"} for item in inspector.get_unique_constraints("knowledge")))
        checks = " ".join(item["sqltext"] for item in inspector.get_check_constraints("knowledge"))
        self.assertIn("mastery_score", checks)
        self.assertIn("confidence_score", checks)
        self.assertIn("MASTERED", checks)
        engine.dispose()

    def test_mastery_status_boundaries_and_evidence_update_are_deterministic(self):
        from backend.knowledge.mastery_engine import calculate_mastery, get_mastery_status
        self.assertEqual(calculate_mastery(0.0, 1.0), 0.6)
        self.assertEqual(calculate_mastery(0.4, 0.8), 0.64)
        self.assertEqual([get_mastery_status(value) for value in (0.0, 0.25, 0.5, 0.75, 0.9)],
                         ["UNKNOWN", "WEAK", "DEVELOPING", "STRONG", "MASTERED"])
        with self.assertRaises(ValueError):
            calculate_mastery(float("nan"), 0.5)

    def test_graph_schema_rejects_duplicate_or_dangling_edges_and_false_evidence(self):
        from pydantic import ValidationError
        from backend.schemas.knowledge import KnowledgeGraph
        with self.assertRaises(ValidationError):
            KnowledgeGraph.model_validate({
                "nodes": [{"node_id": "CON_000001", "node_type": "CONCEPT", "label": "A", "description": "A.", "difficulty": "FOUNDATIONAL", "has_evidence": False, "mastery_score": 0.0, "confidence_score": None, "status": "NO_EVIDENCE", "attempt_count": 0, "correct_count": 0}],
                "edges": [],
            })
        with self.assertRaises(ValidationError):
            KnowledgeGraph.model_validate({
                "nodes": [{"node_id": "LES_000001", "node_type": "LESSON", "label": "A", "owner": "GLOBAL", "level": None}],
                "edges": [{"edge_id": "edge-1", "source": "LES_000001", "target": "CON_999999", "relationship_type": "TEACHES", "strength": 1.0}],
            })

    def test_knowledge_update_uses_cumulative_observations_and_existing_transaction(self):
        from sqlalchemy import create_engine
        from sqlalchemy.orm import Session
        from backend.database.models import Base, Concept, Knowledge, Student
        from backend.services.knowledge_service import update_knowledge_from_evidence

        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        now = datetime.now(timezone.utc)
        with Session(engine) as db, patch("backend.services.knowledge_service.generate_knowledge_id", return_value="KNO_000001"), patch("backend.services.knowledge_service.generate_history_id", side_effect=["HIS_000001", "HIS_000002"]):
            db.add(Student(student_id="STU_000001", name="Learner", email="learner@example.test", password_hash="x", created_at=now, updated_at=now, is_active=True))
            db.add(Concept(concept_id="CON_000001", name="Arrays", description="Sequences.", difficulty="FOUNDATIONAL", created_at=now, updated_at=now))
            db.flush()
            first = update_knowledge_from_evidence(db, "STU_000001", "CON_000001", 1.0, 2, 2, "ASSESSMENT")
            self.assertEqual(first.mastery_score, 0.6)
            self.assertEqual(first.confidence_score, 0.4)
            self.assertEqual(first.attempt_count, 2)
            self.assertEqual(first.status, "DEVELOPING")
            second = update_knowledge_from_evidence(db, "STU_000001", "CON_000001", 0.0, 1, 0, "ASSESSMENT")
            self.assertEqual(second.mastery_score, 0.24)
            self.assertEqual(second.confidence_score, 0.6)
            self.assertEqual(second.attempt_count, 3)
            self.assertEqual(second.correct_count, 2)
            self.assertEqual(second.status, "UNKNOWN")
            db.commit()
            self.assertEqual(db.query(Knowledge).count(), 1)
        engine.dispose()


class KnowledgeGraphApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.dotenv_patcher = patch("backend.config.settings.load_dotenv", return_value=False)
        self.dotenv_patcher.start()
        self.previous = {key: os.environ.get(key) for key in ("WH_DATABASE_PATH", "WH_GENERATED_ROOT", "WH_SESSION_SECRET")}
        os.environ["WH_DATABASE_PATH"] = str(Path(self.temp_dir.name) / "knowledge.sqlite")
        os.environ["WH_GENERATED_ROOT"] = str(Path(self.temp_dir.name) / "generated")
        os.environ["WH_SESSION_SECRET"] = "knowledge-test-session-secret"
        from backend.config.settings import get_settings
        from backend.database.database import get_engine, _get_session_factory
        get_settings.cache_clear()
        _get_session_factory.cache_clear()
        if get_engine.cache_info().currsize:
            get_engine().dispose(close=True)
        get_engine.cache_clear()
        from backend.main import create_app
        self.app = create_app()
        self.lifespan = self.app.router.lifespan_context(self.app)
        await self.lifespan.__aenter__()
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app, raise_app_exceptions=False), base_url="http://testserver")
        registered = await self.client.post("/auth/register", json={"name": "Knowledge Learner", "email": "knowledge@example.test", "password": "safe test password"})
        self.assertEqual(registered.status_code, 201, registered.text)
        self.student_id = registered.json()["data"]["student_id"]
        logged = await self.client.post("/auth/login", json={"email": "knowledge@example.test", "password": "safe test password"})
        self.assertEqual(logged.status_code, 200, logged.text)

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
        self.dotenv_patcher.stop()
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        gc.collect()
        self.temp_dir.cleanup()

    def _seed_graph(self):
        from backend.database.database import get_db_session
        from backend.database.models import Concept, ConceptRelationship, Knowledge, Lesson, LessonConcept, Student
        now = datetime.now(timezone.utc)
        db = get_db_session()
        try:
            global_lesson = db.query(Lesson).filter(Lesson.student_id.is_(None)).order_by(Lesson.lesson_id).first()
            self.global_lesson_id = global_lesson.lesson_id
            db.add_all([
                Concept(concept_id="CON_900001", name="Arrays", description="Ordered sequences.", difficulty="FOUNDATIONAL", created_at=now, updated_at=now),
                Concept(concept_id="CON_900002", name="Search", description="Find a value.", difficulty="INTERMEDIATE", created_at=now, updated_at=now),
                Concept(concept_id="CON_900003", name="Private Other", description="Private concept.", difficulty="ADVANCED", created_at=now, updated_at=now),
                Concept(concept_id="CON_900004", name="Stacks", description="Last-in, first-out structure.", difficulty="FOUNDATIONAL", created_at=now, updated_at=now),
                Student(student_id="STU_900002", name="Other", email="other-knowledge@example.test", password_hash="x", created_at=now, updated_at=now, is_active=True),
            ])
            db.flush()
            db.add_all([
                LessonConcept(lesson_id=self.global_lesson_id, concept_id="CON_900001", importance=1.0),
                LessonConcept(lesson_id=self.global_lesson_id, concept_id="CON_900002", importance=0.7),
                LessonConcept(lesson_id="LES_900001", concept_id="CON_900004", importance=1.0),
                LessonConcept(lesson_id="LES_900002", concept_id="CON_900003", importance=1.0),
            ])
            db.add(Lesson(lesson_id="LES_900001", learning_path_id=None, student_id=self.student_id, topic="Stacks", level=2, title="Stack Basics", objective="Understand stacks.", original_input="{}", notes=None, lesson_json="{}", status="GENERATED", created_at=now, updated_at=now))
            db.add(Lesson(lesson_id="LES_900002", learning_path_id=None, student_id="STU_900002", topic="Private", level=1, title="Other private lesson", objective="Private", original_input="{}", notes=None, lesson_json="{}", status="GENERATED", created_at=now, updated_at=now))
            db.add_all([
                ConceptRelationship(relationship_id="REL_900001", from_concept_id="CON_900001", to_concept_id="CON_900002", relationship_type="PREREQUISITE_OF", strength=1.0, created_at=now),
                ConceptRelationship(relationship_id="REL_900002", from_concept_id="CON_900001", to_concept_id="CON_900003", relationship_type="RELATED_TO", strength=0.5, created_at=now),
                ConceptRelationship(relationship_id="REL_900004", from_concept_id="CON_900002", to_concept_id="CON_900001", relationship_type="REQUIRES", strength=0.8, created_at=now),
                Knowledge(knowledge_id="KNO_900001", student_id=self.student_id, concept_id="CON_900001", mastery_score=0.4, confidence_score=0.2, status="WEAK", attempt_count=1, correct_count=1, last_assessed_at=now, updated_at=now),
                Knowledge(knowledge_id="KNO_900002", student_id="STU_900002", concept_id="CON_900003", mastery_score=1.0, confidence_score=1.0, status="MASTERED", attempt_count=5, correct_count=5, last_assessed_at=now, updated_at=now),
            ])
            db.commit()
        finally:
            db.close()

    async def test_graph_includes_global_and_excludes_another_students_private_data(self):
        self._seed_graph()
        path = f"/students/{self.student_id}/knowledge/graph"
        response = await self.client.get(path)
        self.assertEqual(response.status_code, 200, response.text)
        graph = response.json()["data"]
        nodes = {node["node_id"]: node for node in graph["nodes"]}
        self.assertIn(self.global_lesson_id, nodes)
        self.assertEqual(nodes[self.global_lesson_id]["owner"], "GLOBAL")
        self.assertIsNone(nodes[self.global_lesson_id]["level"])
        self.assertEqual(nodes["LES_900001"]["owner"], "STUDENT")
        self.assertEqual(nodes["LES_900001"]["level"], 2)
        self.assertEqual(nodes["CON_900001"]["mastery_score"], 0.4)
        self.assertEqual(nodes["CON_900001"]["has_evidence"], True)
        self.assertEqual(nodes["CON_900002"]["status"], "NO_EVIDENCE")
        self.assertIsNone(nodes["CON_900002"]["mastery_score"])
        self.assertNotIn("CON_900003", nodes)
        self.assertNotIn("LES_900002", nodes)
        self.assertEqual({edge["relationship_type"] for edge in graph["edges"]}, {"TEACHES", "PREREQUISITE_OF", "REQUIRES"})
        from backend.database.database import get_db_session
        from backend.knowledge.concept_graph import find_missing_prerequisites, get_prerequisites
        db = get_db_session()
        try:
            prereqs = get_prerequisites(db, "CON_900002")
            self.assertEqual([item.concept_id for item in prereqs], ["CON_900001"])
            self.assertEqual([item.concept_id for item in find_missing_prerequisites(db, self.student_id, "CON_900002")], ["CON_900001"])
        finally:
            db.close()
        forbidden = await self.client.get("/students/STU_900002/knowledge/graph")
        self.assertEqual(forbidden.status_code, 403)

    async def test_graph_read_requires_session_and_does_not_create_relationships(self):
        from backend.database.database import get_db_session
        from backend.database.models import ConceptRelationship, LessonConcept, Lesson
        db = get_db_session()
        try:
            before = (db.query(Lesson).count(), db.query(LessonConcept).count(), db.query(ConceptRelationship).count())
        finally:
            db.close()
        response = await self.client.get(f"/students/{self.student_id}/knowledge/graph")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["data"]["edges"], [])
        await self.client.post("/auth/logout")
        unauthorized = await self.client.get(f"/students/{self.student_id}/knowledge/graph")
        self.assertEqual(unauthorized.status_code, 401)
        db = get_db_session()
        try:
            after = (db.query(Lesson).count(), db.query(LessonConcept).count(), db.query(ConceptRelationship).count())
            self.assertEqual(after, before)
        finally:
            db.close()

    async def test_duplicate_relationship_is_rejected_by_existing_database_constraint(self):
        self._seed_graph()
        from backend.database.database import get_db_session
        from backend.database.models import ConceptRelationship
        db = get_db_session()
        try:
            db.add(ConceptRelationship(relationship_id="REL_900003", from_concept_id="CON_900001", to_concept_id="CON_900002", relationship_type="PREREQUISITE_OF", strength=1.0, created_at=datetime.now(timezone.utc)))
            with self.assertRaises(IntegrityError):
                db.flush()
            db.rollback()
            db.add(ConceptRelationship(relationship_id="REL_900005", from_concept_id="CON_900001", to_concept_id="CON_900002", relationship_type="INVALID", strength=1.0, created_at=datetime.now(timezone.utc)))
            with self.assertRaises(IntegrityError):
                db.flush()
            db.rollback()
        finally:
            db.close()
