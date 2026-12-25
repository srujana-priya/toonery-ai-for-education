"""Assessment API, deterministic scoring, persistence, and ownership tests."""
from __future__ import annotations

import gc
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from contextlib import contextmanager
from unittest.mock import patch

import httpx
from sqlalchemy.exc import SQLAlchemyError


def generated_questions(concept_name="Binary Search"):
    return {"questions": [
        {"concept_name": concept_name, "question_type": "MCQ", "question_text": "Choose A.", "options": ["A", "B"], "correct_answer": "A", "explanation": "A is correct.", "marks": 1.0},
        {"concept_name": concept_name, "question_type": "FILL_BLANK", "question_text": "Fill half.", "options": None, "correct_answer": "half", "explanation": "The range halves.", "marks": 1.0},
        {"concept_name": concept_name, "question_type": "SHORT_ANSWER", "question_text": "State the precondition.", "options": None, "correct_answer": "Sorted input", "explanation": "Binary search needs sorted input.", "marks": 2.0},
        {"concept_name": concept_name, "question_type": "CODE_OUTPUT", "question_text": "Run this code:\n```python\nprint(1)\n```\nWhat is the output?", "options": None, "correct_answer": "1", "explanation": "The code prints one.", "marks": 2.0},
        {"concept_name": concept_name, "question_type": "MCQ", "question_text": "Choose B.", "options": ["A", "B"], "correct_answer": "B", "explanation": "B is correct.", "marks": 1.0},
    ]}


def unicode_codepoints(value):
    return tuple(ord(char) for char in value)


class AssessmentWorkflowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.dotenv_patcher = patch("backend.config.settings.load_dotenv", return_value=False)
        self.dotenv_patcher.start()
        self.previous = {key: os.environ.get(key) for key in ("WH_DATABASE_PATH", "WH_GENERATED_ROOT", "WH_SESSION_SECRET")}
        os.environ["WH_DATABASE_PATH"] = str(Path(self.temp_dir.name) / "assessments.sqlite")
        os.environ["WH_GENERATED_ROOT"] = str(Path(self.temp_dir.name) / "generated")
        os.environ["WH_SESSION_SECRET"] = "assessment-test-session-secret"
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
        response = await self.client.post("/auth/register", json={"name": "Assessment Learner", "email": "assessment@example.test", "password": "safe test password"})
        self.assertEqual(response.status_code, 201, response.text)
        self.student_id = response.json()["data"]["student_id"]
        logged_in = await self.client.post("/auth/login", json={"email": "assessment@example.test", "password": "safe test password"})
        self.assertEqual(logged_in.status_code, 200, logged_in.text)
        self.lesson_id = self._seed_student_lesson(self.student_id)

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

    def _seed_student_lesson(self, student_id):
        from backend.database.database import get_db_session
        from backend.database.models import Concept, Lesson, LessonConcept
        from backend.database.repositories import create_concept, create_lesson, create_lesson_concept
        from backend.utils.ids import generate_concept_id, generate_lesson_id
        from backend.utils.json_utils import serialize_json
        now = datetime.now(timezone.utc)
        content = {
            "topic": "Binary Search", "level": 2, "title": "Binary Search Basics",
            "objective": "Understand binary search.", "prerequisites": [],
            "explanation": "Each step halves a sorted search range.",
            "concepts": [{"name": "Binary Search", "description": "Search over sorted data.", "difficulty": "INTERMEDIATE", "importance": 1.0}],
            "examples": [], "important_points": [], "visual_requirements": [], "assessment_points": [],
        }
        db = get_db_session()
        try:
            concept_id = generate_concept_id()
            create_concept(db, Concept(concept_id=concept_id, name="binary search", description="Search over sorted data.", difficulty="INTERMEDIATE", created_at=now, updated_at=now))
            lesson_id = generate_lesson_id()
            create_lesson(db, Lesson(lesson_id=lesson_id, learning_path_id=None, student_id=student_id, topic="Binary Search", level=2, title="Binary Search Basics", objective="Understand binary search.", original_input="{}", notes=None, lesson_json=serialize_json(content), status="GENERATED", created_at=now, updated_at=now))
            create_lesson_concept(db, LessonConcept(lesson_id=lesson_id, concept_id=concept_id, importance=1.0))
            db.commit()
            return lesson_id
        finally:
            db.close()

    @contextmanager
    def _provider(self, concept_name="Binary Search", *, fallback_questions=None):
        with patch(
            "backend.assessment.question_generator.generate_groq_structured_content",
            return_value=generated_questions(concept_name),
        ) as primary, patch(
            "backend.assessment.question_generator.generate_gemini_structured_content",
            return_value=fallback_questions if fallback_questions is not None else generated_questions(concept_name),
        ):
            yield primary

    async def _create_assessment(self, lesson_id=None, level=None):
        body = {"level": level} if level is not None else None
        return await self.client.post(f"/lessons/{lesson_id or self.lesson_id}/assessment", json=body)

    async def test_assessment_generation_hides_answers_and_reuses_existing_assessment(self):
        with self._provider():
            created = await self._create_assessment()
        self.assertEqual(created.status_code, 201, created.text)
        assessment = created.json()["data"]
        self.assertEqual(assessment["status"], "READY")
        fetched = await self.client.get(f"/assessments/{assessment['assessment_id']}")
        self.assertEqual(fetched.status_code, 200)
        questions = fetched.json()["data"]["questions"]
        self.assertEqual(len(questions), 5)
        self.assertEqual({item["difficulty"] for item in questions}, {"2"})
        self.assertNotIn("correct_answer", json.dumps(questions))
        self.assertNotIn("explanation", json.dumps(questions))
        with self._provider() as provider:
            repeated = await self._create_assessment()
        self.assertEqual(repeated.json()["data"]["assessment_id"], assessment["assessment_id"])
        provider.assert_not_called()

    async def test_unicode_punctuation_round_trips_through_validation_storage_and_api(self):
        from backend.database.database import get_db_session
        from backend.database.models import AssessmentQuestion

        punctuation = "ASCII- EN– NB‑ EM— MINUS− ELLIPSIS… QUOTES ‘x’"
        proposals = generated_questions()
        first = proposals["questions"][0]
        first["question_text"] = f"Choose the label containing: {punctuation}"
        first["options"] = ["plain", f"label {punctuation}"]
        first["correct_answer"] = first["options"][1]
        first["explanation"] = f"The exact punctuation is preserved: {punctuation}"

        with patch(
            "backend.assessment.question_generator.generate_groq_structured_content",
            return_value=proposals,
        ):
            created = await self._create_assessment()
        self.assertEqual(created.status_code, 201, created.text)
        assessment_id = created.json()["data"]["assessment_id"]

        before = await self.client.get(f"/assessments/{assessment_id}")
        self.assertEqual(before.status_code, 200, before.text)
        question = before.json()["data"]["questions"][0]
        expected_question_text = f"Choose the label containing: {punctuation}"
        expected_option = f"label {punctuation}"
        expected_explanation = f"The exact punctuation is preserved: {punctuation}"
        self.assertEqual(unicode_codepoints(question["question_text"]), unicode_codepoints(expected_question_text))
        self.assertEqual(unicode_codepoints(question["options"][1]), unicode_codepoints(expected_option))
        self.assertNotIn("correct_answer", question)
        self.assertNotIn("explanation", question)

        session = get_db_session()
        try:
            stored = session.query(AssessmentQuestion).filter_by(
                assessment_id=assessment_id, question_id=question["question_id"]
            ).one()
            self.assertEqual(unicode_codepoints(stored.question_text), unicode_codepoints(expected_question_text))
            self.assertEqual(unicode_codepoints(stored.correct_answer), unicode_codepoints(expected_option))
            self.assertEqual(unicode_codepoints(stored.explanation), unicode_codepoints(expected_explanation))
        finally:
            session.close()

        attempt_response = await self.client.post(f"/assessments/{assessment_id}/attempts")
        self.assertEqual(attempt_response.status_code, 201, attempt_response.text)
        attempt_id = attempt_response.json()["data"]["attempt_id"]
        answers = [
            {"question_id": item["question_id"], "student_answer": f"wrong-{index}"}
            for index, item in enumerate(before.json()["data"]["questions"])
        ]
        submitted = await self.client.post(f"/attempts/{attempt_id}/submit", json={"answers": answers})
        self.assertEqual(submitted.status_code, 200, submitted.text)

        after = await self.client.get(f"/attempts/{attempt_id}")
        self.assertEqual(after.status_code, 200, after.text)
        # Decode the actual HTTP JSON bytes as UTF-8, then compare code points
        # after JSON parsing to distinguish stored/API values from console glyphs.
        wire_text = after.content.decode("utf-8")
        serialized_data = json.loads(wire_text)["data"]
        result_question = next(
            answer for answer in serialized_data["answers"]
            if answer["question_id"] == question["question_id"]
        )
        self.assertEqual(unicode_codepoints(result_question["question_text"]), unicode_codepoints(expected_question_text))
        self.assertEqual(unicode_codepoints(result_question["correct_answer"]), unicode_codepoints(expected_option))
        self.assertEqual(unicode_codepoints(result_question["explanation"]), unicode_codepoints(expected_explanation))

    async def test_global_lesson_requires_explicit_level_and_materializes_concepts_atomically(self):
        from backend.database.database import get_db_session
        from backend.database.models import Concept, Lesson
        from backend.utils.ids import generate_concept_id
        db = get_db_session()
        try:
            global_lesson = db.query(Lesson).filter(Lesson.student_id.is_(None)).order_by(Lesson.lesson_id).first()
            global_id = global_lesson.lesson_id
            now = datetime.now(timezone.utc)
            db.add(Concept(concept_id=generate_concept_id(), name="data structure", description="Existing canonical description.", difficulty="ADVANCED", created_at=now, updated_at=now))
            db.commit()
        finally:
            db.close()
        missing = await self._create_assessment(lesson_id=global_id)
        self.assertEqual(missing.status_code, 400)
        with self._provider("Data Structure"):
            created = await self._create_assessment(lesson_id=global_id, level=1)
        self.assertEqual(created.status_code, 201, created.text)
        assessment_id = created.json()["data"]["assessment_id"]
        attempt = await self.client.post(f"/assessments/{assessment_id}/attempts")
        self.assertEqual(attempt.status_code, 201, attempt.text)
        questions = (await self.client.get(f"/assessments/{assessment_id}")).json()["data"]["questions"]
        correct_values = ["A", "half", "Sorted input", "1", "B"]
        submitted = await self.client.post(f"/attempts/{attempt.json()['data']['attempt_id']}/submit", json={
            "answers": [
                {"question_id": question["question_id"], "student_answer": answer}
                for question, answer in zip(questions, correct_values)
            ]
        })
        self.assertEqual(submitted.status_code, 200, submitted.text)
        from backend.database.models import Knowledge
        db = get_db_session()
        try:
            self.assertEqual(db.query(Knowledge).filter_by(student_id=self.student_id).count(), 1)
            self.assertEqual(db.query(Knowledge).filter_by(student_id=self.student_id).one().status, "DEVELOPING")
        finally:
            db.close()
        graph_response = await self.client.get(f"/students/{self.student_id}/knowledge/graph")
        self.assertEqual(graph_response.status_code, 200, graph_response.text)
        graph_data = graph_response.json()["data"]
        self.assertTrue(any(node["node_id"] == global_id and node["level"] is None for node in graph_data["nodes"]))
        self.assertTrue(any(node["node_type"] == "CONCEPT" and node["has_evidence"] for node in graph_data["nodes"]))
        from backend.database.database import get_db_session
        from backend.database.repositories import get_concept_by_name, get_lesson_concepts
        db = get_db_session()
        try:
            self.assertTrue(get_lesson_concepts(db, global_id))
            self.assertEqual(get_concept_by_name(db, " Data   Structure ").difficulty, "ADVANCED")
            persisted = db.get(Lesson, global_id)
            self.assertIsNone(persisted.lesson_json)
            self.assertIsNone(persisted.level)
        finally:
            db.close()
        await self.client.post("/auth/register", json={"name": "Other Learner", "email": "other@example.test", "password": "safe test password"})
        await self.client.post("/auth/login", json={"email": "other@example.test", "password": "safe test password"})
        self.assertEqual((await self.client.get(f"/assessments/{assessment_id}")).status_code, 403)

    async def test_submission_scores_on_server_persists_answers_and_allows_repeat_attempt(self):
        with self._provider():
            created = await self._create_assessment()
        assessment_id = created.json()["data"]["assessment_id"]
        start = await self.client.post(f"/assessments/{assessment_id}/attempts")
        self.assertEqual(start.status_code, 201, start.text)
        attempt_id = start.json()["data"]["attempt_id"]
        repeated_start = await self.client.post(f"/assessments/{assessment_id}/attempts")
        self.assertEqual(repeated_start.json()["data"]["attempt_id"], attempt_id)
        data = (await self.client.get(f"/assessments/{assessment_id}")).json()["data"]
        question_ids = [item["question_id"] for item in data["questions"]]
        answers = [
            {"question_id": question_ids[0], "student_answer": " a "},
            {"question_id": question_ids[1], "student_answer": "HALF"},
            {"question_id": question_ids[2], "student_answer": " sorted   INPUT "},
            {"question_id": question_ids[3], "student_answer": "1"},
            {"question_id": question_ids[4], "student_answer": "wrong"},
        ]
        submitted = await self.client.post(f"/attempts/{attempt_id}/submit", json={"answers": answers, "score": 100})
        self.assertEqual(submitted.status_code, 400, "client score must be rejected by strict request validation")
        submitted = await self.client.post(f"/attempts/{attempt_id}/submit", json={"answers": answers})
        self.assertEqual(submitted.status_code, 200, submitted.text)
        self.assertEqual(submitted.json()["data"]["score"], 6.0)
        self.assertEqual(submitted.json()["data"]["percentage"], round(6 / 7 * 100, 2))
        result = await self.client.get(f"/attempts/{attempt_id}")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(len(result.json()["data"]["answers"]), 5)
        self.assertIn("correct_answer", result.json()["data"]["answers"][0])
        from backend.database.database import get_db_session
        from backend.database.models import Knowledge, LearningHistory
        db = get_db_session()
        try:
            knowledge = db.query(Knowledge).filter_by(student_id=self.student_id).one()
            self.assertAlmostEqual(knowledge.mastery_score, round(6 / 7, 4) * 0.6)
            self.assertEqual(knowledge.status, "DEVELOPING")
            self.assertEqual(knowledge.attempt_count, 5)
            self.assertEqual(knowledge.correct_count, 4)
            self.assertEqual(knowledge.confidence_score, 1.0)
            first_mastery = knowledge.mastery_score
        finally:
            db.close()
        duplicate = await self.client.post(f"/attempts/{attempt_id}/submit", json={"answers": answers})
        self.assertEqual(duplicate.status_code, 409)
        db = get_db_session()
        try:
            unchanged = db.query(Knowledge).filter_by(student_id=self.student_id).one()
            self.assertEqual(unchanged.mastery_score, first_mastery)
            self.assertEqual(unchanged.attempt_count, 5)
        finally:
            db.close()
        second = await self.client.post(f"/assessments/{assessment_id}/attempts")
        self.assertEqual(second.status_code, 201, second.text)
        self.assertEqual(second.json()["data"]["attempt_number"], 2)
        second_id = second.json()["data"]["attempt_id"]
        incorrect = [{"question_id": question_id, "student_answer": "incorrect"} for question_id in question_ids]
        completed_second = await self.client.post(f"/attempts/{second_id}/submit", json={"answers": incorrect})
        self.assertEqual(completed_second.status_code, 200, completed_second.text)
        db = get_db_session()
        try:
            updated = db.query(Knowledge).filter_by(student_id=self.student_id).one()
            self.assertAlmostEqual(updated.mastery_score, first_mastery * 0.4)
            self.assertEqual(updated.attempt_count, 10)
            self.assertEqual(updated.correct_count, 4)
            self.assertEqual(updated.confidence_score, 1.0)
            self.assertEqual(db.query(LearningHistory).filter_by(student_id=self.student_id, event_type="KNOWLEDGE_UPDATED").count(), 2)
        finally:
            db.close()
        history = await self.client.get(f"/students/{self.student_id}/assessments/history")
        self.assertEqual(history.status_code, 200)
        self.assertEqual(len(history.json()["data"]["attempts"]), 2)

    async def test_knowledge_failure_rolls_back_completed_attempt_answers_and_history(self):
        from backend.database.database import get_db_session
        from backend.database.models import AssessmentAnswer, Knowledge, LearningHistory
        with self._provider():
            assessment = await self._create_assessment()
        assessment_id = assessment.json()["data"]["assessment_id"]
        attempt = await self.client.post(f"/assessments/{assessment_id}/attempts")
        attempt_id = attempt.json()["data"]["attempt_id"]
        questions = (await self.client.get(f"/assessments/{assessment_id}")).json()["data"]["questions"]
        answers = [{"question_id": item["question_id"], "student_answer": "A"} for item in questions]
        with patch("backend.services.knowledge_service.update_knowledge_from_evidence", side_effect=SQLAlchemyError("injected")):
            response = await self.client.post(f"/attempts/{attempt_id}/submit", json={"answers": answers})
        self.assertEqual(response.status_code, 500)
        db = get_db_session()
        try:
            from backend.database.repositories import get_assessment_attempt
            self.assertEqual(get_assessment_attempt(db, attempt_id).status, "IN_PROGRESS")
            self.assertEqual(db.query(AssessmentAnswer).filter_by(attempt_id=attempt_id).count(), 0)
            self.assertEqual(db.query(Knowledge).filter_by(student_id=self.student_id).count(), 0)
            completion_events = db.query(LearningHistory).filter_by(event_type="ASSESSMENT_ATTEMPT_COMPLETED", entity_id=attempt_id).count()
            self.assertEqual(completion_events, 0)
        finally:
            db.close()

    async def test_missing_duplicate_foreign_and_blank_answers_are_rejected_without_saving(self):
        from backend.database.database import get_db_session
        from backend.database.models import Knowledge
        with self._provider():
            assessment = await self._create_assessment()
        assessment_id = assessment.json()["data"]["assessment_id"]
        attempt = await self.client.post(f"/assessments/{assessment_id}/attempts")
        attempt_id = attempt.json()["data"]["attempt_id"]
        questions = (await self.client.get(f"/assessments/{assessment_id}")).json()["data"]["questions"]
        qids = [q["question_id"] for q in questions]
        duplicate = [{"question_id": qids[0], "student_answer": "A"}] * 5
        unknown = [{"question_id": "QUE_999999", "student_answer": "A"}] + [
            {"question_id": question_id, "student_answer": "A"} for question_id in qids[1:]
        ]
        for answers in (duplicate, unknown, [{"question_id": qids[0], "student_answer": "A"}], [{"question_id": qids[0], "student_answer": " "}] * 5):
            response = await self.client.post(f"/attempts/{attempt_id}/submit", json={"answers": answers})
            self.assertIn(response.status_code, (400, 422))
        result = await self.client.get(f"/attempts/{attempt_id}")
        self.assertEqual(result.json()["data"]["attempt"]["status"], "IN_PROGRESS")
        self.assertEqual(result.json()["data"]["answers"], [])
        db = get_db_session()
        try:
            self.assertEqual(db.query(Knowledge).filter_by(student_id=self.student_id).count(), 0)
        finally:
            db.close()

    async def test_other_student_cannot_read_or_submit_assessment_and_history_is_scoped(self):
        with self._provider():
            created = await self._create_assessment()
        assessment_id = created.json()["data"]["assessment_id"]
        attempt = await self.client.post(f"/assessments/{assessment_id}/attempts")
        attempt_id = attempt.json()["data"]["attempt_id"]
        other = await self.client.post("/auth/register", json={"name": "Other Learner", "email": "other@example.test", "password": "safe test password"})
        self.assertEqual(other.status_code, 201)
        other_id = other.json()["data"]["student_id"]
        logged = await self.client.post("/auth/login", json={"email": "other@example.test", "password": "safe test password"})
        self.assertEqual(logged.status_code, 200)
        self.assertEqual((await self.client.get(f"/assessments/{assessment_id}")).status_code, 403)
        self.assertEqual((await self.client.get(f"/attempts/{attempt_id}")).status_code, 403)
        self.assertEqual((await self.client.post(f"/assessments/{assessment_id}/attempts")).status_code, 403)
        self.assertEqual((await self.client.post(f"/lessons/{self.lesson_id}/assessment")).status_code, 403)
        self.assertEqual((await self.client.get(f"/students/{self.student_id}/assessments/history")).status_code, 403)
        own_history = await self.client.get(f"/students/{other_id}/assessments/history")
        self.assertEqual(own_history.status_code, 200)
        self.assertEqual(own_history.json()["data"]["attempts"], [])

    async def test_assessment_routes_require_the_wh_session(self):
        await self.client.post("/auth/logout")
        response = await self.client.get("/assessments/ASM_000001")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["error"]["code"], "UNAUTHORIZED")

    async def test_global_assessment_uses_explicit_level_and_rejects_missing_coverage(self):
        from backend.database.database import get_db_session
        from backend.database.models import Lesson
        db = get_db_session()
        try:
            global_id = db.query(Lesson).filter(Lesson.student_id.is_(None)).order_by(Lesson.lesson_id).first().lesson_id
        finally:
            db.close()
        response = await self.client.post(f"/lessons/{global_id}/assessment", json={"level": 3})
        self.assertEqual(response.status_code, 503)
        from backend.database.database import get_db_session
        from backend.database.models import Assessment
        db = get_db_session()
        try:
            self.assertEqual(db.query(Assessment).count(), 0)
        finally:
            db.close()

    async def test_global_assessment_does_not_reuse_questions_at_a_different_level(self):
        from backend.database.database import get_db_session
        from backend.database.models import Lesson
        from backend.services.curriculum_service import resolve_global_lesson_content
        db = get_db_session()
        try:
            global_id = db.query(Lesson).filter(Lesson.student_id.is_(None)).order_by(Lesson.lesson_id).first().lesson_id
            content, version = resolve_global_lesson_content(db, global_id, 1)
        finally:
            db.close()
        with self._provider("Data Structure"):
            created = await self._create_assessment(lesson_id=global_id, level=1)
        self.assertEqual(created.status_code, 201, created.text)

        # Simulate valid curated coverage for another explicit level. The
        # existing assessment has no level column; its persisted questions do.
        alternate = dict(content)
        alternate["level"] = 2
        with patch(
            "backend.services.assessment_service.resolve_global_lesson_content",
            return_value=(alternate, version),
        ), self._provider("Data Structure") as provider:
            conflict = await self._create_assessment(lesson_id=global_id, level=2)
        self.assertEqual(conflict.status_code, 409, conflict.text)
        self.assertEqual(conflict.json()["error"]["code"], "ASSESSMENT_LEVEL_CONFLICT")
        provider.assert_not_called()

    async def test_provider_or_database_failure_does_not_leave_partial_assessment(self):
        from backend.database.database import get_db_session
        from backend.database.models import Assessment
        with self._provider(fallback_questions={"questions": []}) as provider:
            provider.return_value = {"questions": []}
            failed = await self._create_assessment()
        self.assertEqual(failed.status_code, 502)
        db = get_db_session()
        try:
            self.assertEqual(db.query(Assessment).count(), 0)
        finally:
            db.close()
        with self._provider(), patch("backend.database.repositories.create_assessment_question", side_effect=SQLAlchemyError("injected")):
            failed = await self._create_assessment()
        self.assertEqual(failed.status_code, 500)
        db = get_db_session()
        try:
            self.assertEqual(db.query(Assessment).count(), 0)
        finally:
            db.close()


class AssessmentEvaluatorTests(unittest.TestCase):
    def test_scoring_is_deterministic_full_or_zero_and_code_output_is_case_sensitive(self):
        from backend.assessment.evaluator import evaluate_attempt
        questions = [
            {"question_id": f"QUE_{index:06d}", "concept_id": "CON_000001", "question_type": kind, "correct_answer": answer, "explanation": "Explain.", "marks": 1.0}
            for index, (kind, answer) in enumerate((("MCQ", "Yes"), ("FILL_BLANK", "two words"), ("SHORT_ANSWER", "A tree"), ("CODE_OUTPUT", "A=1"), ("MCQ", "No")), 1)
        ]
        answers = [
            {"question_id": "QUE_000001", "student_answer": " yes "},
            {"question_id": "QUE_000002", "student_answer": "TWO   WORDS"},
            {"question_id": "QUE_000003", "student_answer": "a tree"},
            {"question_id": "QUE_000004", "student_answer": "a=1"},
            {"question_id": "QUE_000005", "student_answer": "No"},
        ]
        result = evaluate_attempt({"questions": questions}, answers)
        self.assertEqual(result["score"], 4.0)
        self.assertEqual(result["percentage"], 80.0)
        self.assertEqual(result["concept_evidence"][0]["observation_count"], 5)
        self.assertEqual(result["concept_evidence"][0]["correct_count"], 4)

    def test_groq_success_does_not_call_gemini(self):
        from backend.assessment.question_generator import generate_assessment_questions
        with patch("backend.assessment.question_generator.generate_groq_structured_content", return_value=generated_questions()) as groq, patch(
            "backend.assessment.question_generator.generate_gemini_structured_content"
        ) as gemini:
            result = generate_assessment_questions({"title": "Lesson"}, [{"name": "Binary Search", "description": "Search."}])
        self.assertEqual(len(result), 5)
        groq.assert_called_once()
        gemini.assert_not_called()

    def test_eligible_groq_timeout_uses_same_validator_on_gemini_output(self):
        from backend.ai.groq_client import GroqTimeoutError
        from backend.assessment.question_generator import generate_assessment_questions
        with patch(
            "backend.assessment.question_generator.generate_groq_structured_content",
            side_effect=GroqTimeoutError(category="read_timeout", fallback_eligible=True),
        ) as groq, patch(
            "backend.assessment.question_generator.generate_gemini_structured_content",
            return_value=generated_questions(),
        ) as gemini:
            result = generate_assessment_questions({"title": "Lesson"}, [{"name": "Binary Search", "description": "Search."}])
        self.assertEqual(len(result), 5)
        groq.assert_called_once()
        gemini.assert_called_once()

    def test_both_assessment_providers_failing_returns_no_question_data(self):
        from backend.ai.gemini_client import GeminiAPIError
        from backend.ai.groq_client import GroqTimeoutError
        from backend.assessment.question_generator import generate_assessment_questions
        with patch(
            "backend.assessment.question_generator.generate_groq_structured_content",
            side_effect=GroqTimeoutError(category="read_timeout", fallback_eligible=True),
        ) as groq, patch(
            "backend.assessment.question_generator.generate_gemini_structured_content",
            side_effect=GeminiAPIError("provider detail"),
        ) as gemini:
            with self.assertRaises(GeminiAPIError):
                generate_assessment_questions({"title": "Lesson"}, [{"name": "Binary Search", "description": "Search."}])
        groq.assert_called_once()
        gemini.assert_called_once()

    def test_invalid_groq_output_falls_back_and_invalid_gemini_is_rejected(self):
        from backend.assessment.question_generator import AssessmentQuestionGenerationError, generate_assessment_questions
        with patch(
            "backend.assessment.question_generator.generate_groq_structured_content",
            return_value={"questions": []},
        ) as groq, patch(
            "backend.assessment.question_generator.generate_gemini_structured_content",
            return_value={"questions": []},
        ) as gemini:
            with self.assertRaises(AssessmentQuestionGenerationError):
                generate_assessment_questions({"title": "Lesson"}, [{"name": "Binary Search", "description": "Search."}])
        groq.assert_called_once()
        gemini.assert_called_once()

    def test_local_groq_configuration_failure_does_not_call_gemini(self):
        from backend.ai.groq_client import GroqConfigurationError
        from backend.assessment.question_generator import generate_assessment_questions
        with patch(
            "backend.assessment.question_generator.generate_groq_structured_content",
            side_effect=GroqConfigurationError(),
        ), patch("backend.assessment.question_generator.generate_gemini_structured_content") as gemini:
            with self.assertRaises(GroqConfigurationError):
                generate_assessment_questions({"title": "Lesson"}, [{"name": "Binary Search", "description": "Search."}])
        gemini.assert_not_called()

    def test_permanent_groq_request_error_does_not_call_gemini(self):
        from backend.ai.groq_client import GroqAPIError
        from backend.assessment.question_generator import generate_assessment_questions
        with patch(
            "backend.assessment.question_generator.generate_groq_structured_content",
            side_effect=GroqAPIError(400, category="invalid_request", fallback_eligible=False),
        ), patch("backend.assessment.question_generator.generate_gemini_structured_content") as gemini:
            with self.assertRaises(GroqAPIError):
                generate_assessment_questions({"title": "Lesson"}, [{"name": "Binary Search", "description": "Search."}])
        gemini.assert_not_called()

    def test_invalid_input_calls_neither_provider(self):
        from backend.assessment.question_generator import AssessmentQuestionGenerationError, generate_assessment_questions
        with patch("backend.assessment.question_generator.generate_groq_structured_content") as groq, patch(
            "backend.assessment.question_generator.generate_gemini_structured_content"
        ) as gemini:
            with self.assertRaises(AssessmentQuestionGenerationError):
                generate_assessment_questions({"title": "Lesson"}, [])
        groq.assert_not_called()
        gemini.assert_not_called()

    def test_question_generator_rejects_unknown_concept_names_and_incorrect_count(self):
        from backend.assessment.question_generator import generate_assessment_questions, AssessmentQuestionGenerationError
        concept = [{"name": "Binary Search", "description": "Search."}]
        with patch("backend.assessment.question_generator.generate_groq_structured_content", return_value=generated_questions("Unknown")), patch(
            "backend.assessment.question_generator.generate_gemini_structured_content", return_value=generated_questions("Unknown")
        ):
            with self.assertRaises(AssessmentQuestionGenerationError):
                generate_assessment_questions({"title": "Lesson"}, concept)
        with patch("backend.assessment.question_generator.generate_groq_structured_content", return_value={"questions": []}), patch(
            "backend.assessment.question_generator.generate_gemini_structured_content", return_value={"questions": []}
        ):
            with self.assertRaises(AssessmentQuestionGenerationError):
                generate_assessment_questions({"title": "Lesson"}, concept)

    def test_groq_response_parser_preserves_unicode_punctuation_codepoints(self):
        from backend.ai.groq_client import _parse_success

        punctuation = "ASCII- EN– NB‑ EM— MINUS− ELLIPSIS… QUOTES ‘x’"
        generated = {"question_text": punctuation}
        model_content = json.dumps(generated, ensure_ascii=False, separators=(",", ":"))
        provider_body = json.dumps(
            {"choices": [{"message": {"content": model_content}}]},
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        response = httpx.Response(
            200,
            headers={"Content-Type": "application/json; charset=utf-8"},
            content=provider_body,
        )

        parsed = _parse_success(response, [])
        self.assertEqual(unicode_codepoints(parsed["question_text"]), unicode_codepoints(punctuation))

    def test_conceptual_question_mislabeled_code_output_is_rejected(self):
        from backend.assessment.question_generator import AssessmentQuestionGenerationError, generate_assessment_questions

        invalid = generated_questions()
        invalid["questions"][3]["question_text"] = (
            "Assume a dynamic array stack starts with capacity 2. After pushing 1, 2, then 3, "
            "what is the new capacity?"
        )
        with patch(
            "backend.assessment.question_generator.generate_groq_structured_content",
            return_value=invalid,
        ) as groq, patch(
            "backend.assessment.question_generator.generate_gemini_structured_content",
            return_value=invalid,
        ) as gemini:
            with self.assertRaises(AssessmentQuestionGenerationError):
                generate_assessment_questions(
                    {"title": "Lesson"}, [{"name": "Binary Search", "description": "Search."}]
                )
        groq.assert_called_once()
        gemini.assert_called_once()

    def test_valid_code_output_question_is_accepted_and_prompt_defines_types(self):
        from backend.assessment.question_generator import _assessment_prompt, generate_assessment_questions

        concept = [{"name": "Binary Search", "description": "Search."}]
        prompt = _assessment_prompt({"title": "Lesson"}, concept)
        self.assertIn("concrete, non-empty fenced code", prompt)
        self.assertIn("scenario-based question", prompt)
        self.assertIn("SHORT_ANSWER asks for a concise conceptual explanation", prompt)
        with patch(
            "backend.assessment.question_generator.generate_groq_structured_content",
            return_value=generated_questions(),
        ):
            result = generate_assessment_questions({"title": "Lesson"}, concept)
        code_question = result[3]
        self.assertEqual(code_question["question_type"], "CODE_OUTPUT")
        self.assertIn("```python\nprint(1)\n```", code_question["question_text"])
        self.assertIn("What is the output?", code_question["question_text"])

    def test_invalid_groq_code_output_proposal_falls_back_to_valid_gemini(self):
        from backend.assessment.question_generator import generate_assessment_questions

        invalid = generated_questions()
        invalid["questions"][3]["question_text"] = (
            "Assume a dynamic array stack starts with capacity 2. After pushing 1, 2, then 3, "
            "what is the new capacity?"
        )
        concept = [{"name": "Binary Search", "description": "Search."}]
        with patch(
            "backend.assessment.question_generator.generate_groq_structured_content",
            return_value=invalid,
        ) as groq, patch(
            "backend.assessment.question_generator.generate_gemini_structured_content",
            return_value=generated_questions(),
        ) as gemini:
            result = generate_assessment_questions({"title": "Lesson"}, concept)
        self.assertEqual(len(result), 5)
        self.assertIn("```python", result[3]["question_text"])
        groq.assert_called_once()
        gemini.assert_called_once()
