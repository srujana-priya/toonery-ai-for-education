"""Transactional assessment generation, submission, and result retrieval."""
from __future__ import annotations

import json
from contextlib import contextmanager
from datetime import datetime, timezone

from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from backend.ai.groq_client import (
    GroqAPIError,
    GroqConfigurationError,
    GroqRateLimitError,
    GroqTimeoutError,
)
from backend.assessment.evaluator import AssessmentEvaluationError, evaluate_attempt
from backend.assessment.question_generator import (
    AssessmentQuestionGenerationError,
    generate_assessment_questions,
)
from backend.database import repositories
from backend.database.models import (
    Assessment,
    AssessmentAnswer,
    AssessmentAttempt,
    AssessmentQuestion,
    Concept,
    LearningHistory,
    LessonConcept,
)
from backend.schemas.lesson import GeminiLessonContent
from backend.services.curriculum_service import GlobalLessonContentError, resolve_global_lesson_content
from backend.utils.ids import (
    generate_answer_id,
    generate_assessment_id,
    generate_attempt_id,
    generate_concept_id,
    generate_history_id,
    generate_question_id,
)
from backend.utils.json_utils import serialize_json
from backend.utils.validators import validate_identifier, validate_level


class AssessmentWorkflowError(Exception):
    """An expected, safe assessment workflow error for HTTP mapping."""

    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code


def _error(status_code: int, code: str, message: str):
    return AssessmentWorkflowError(status_code, code, message)


def _normalize_name(value: str) -> str:
    return " ".join(value.strip().lower().split())


@contextmanager
def _write_transaction(db: Session):
    """Serialize assessment/attempt write decisions on the supported SQLite DB."""
    if db.in_transaction():
        db.rollback()
    if db.get_bind().dialect.name != "sqlite":
        raise _error(500, "DATABASE_ERROR", "Assessment persistence requires SQLite.")
    try:
        db.connection().exec_driver_sql("BEGIN IMMEDIATE")
        yield
        db.commit()
    except Exception:
        db.rollback()
        raise


def _resolve_source(db: Session, student_id: str, lesson_id: str, requested_level: int | None):
    try:
        validate_identifier(student_id, "STU")
        validate_identifier(lesson_id, "LES")
        if requested_level is not None:
            validate_level(requested_level)
    except (TypeError, ValueError):
        raise _error(400, "INVALID_INPUT", "A valid lesson ID and level are required.") from None

    lesson = repositories.get_lesson(db, lesson_id)
    if lesson is None:
        raise _error(404, "LESSON_NOT_FOUND", "The requested lesson was not found.")
    if lesson.student_id is not None and lesson.student_id != student_id:
        raise _error(403, "FORBIDDEN", "The requested lesson is not available.")

    content_version = None
    if lesson.student_id is None:
        if requested_level is None:
            raise _error(400, "INVALID_INPUT", "A level is required for a global curriculum lesson.")
        try:
            content, content_version = resolve_global_lesson_content(db, lesson_id, requested_level)
        except GlobalLessonContentError as exc:
            status_code = 400 if exc.code == "INVALID_INPUT" else 503
            code = "INVALID_INPUT" if status_code == 400 else "ASSESSMENT_UNAVAILABLE"
            raise _error(status_code, code, "Validated curated assessment content is unavailable.") from None
        level = requested_level
        concept_sources = content["concepts"]
        concepts = [
            {
                "name": item["name"],
                "description": item["description"],
                "difficulty": item["difficulty"],
                "importance": item["importance"],
            }
            for item in concept_sources
        ]
        global_content = True
    else:
        if lesson.status != "GENERATED" or not lesson.lesson_json:
            raise _error(409, "ASSESSMENT_UNAVAILABLE", "Validated lesson content is required for an assessment.")
        try:
            level = validate_level(lesson.level)
            content = GeminiLessonContent.model_validate(json.loads(lesson.lesson_json), strict=True).model_dump(mode="json")
        except (TypeError, ValueError, ValidationError, json.JSONDecodeError):
            raise _error(409, "ASSESSMENT_UNAVAILABLE", "Validated lesson content is required for an assessment.") from None
        if requested_level is not None and requested_level != level:
            raise _error(400, "INVALID_INPUT", "The requested level does not match the lesson's stored level.")
        if content.get("level") != level:
            raise _error(409, "ASSESSMENT_UNAVAILABLE", "Validated lesson content is required for an assessment.")
        mapped = []
        for link in repositories.get_lesson_concepts(db, lesson_id):
            concept = repositories.get_concept(db, link.concept_id)
            if concept is not None:
                mapped.append({
                    "concept_id": concept.concept_id,
                    "name": concept.name,
                    "description": concept.description,
                    "difficulty": concept.difficulty,
                    "importance": link.importance,
                })
        concepts = mapped
        global_content = False

    if not concepts:
        raise _error(409, "ASSESSMENT_UNAVAILABLE", "Lesson concepts are required for an assessment.")
    normalized = [_normalize_name(item["name"]) for item in concepts]
    if any(not name for name in normalized) or len(set(normalized)) != len(normalized):
        raise _error(409, "ASSESSMENT_UNAVAILABLE", "Lesson concept mappings are invalid.")
    return lesson, content, level, concepts, global_content, content_version


def _public_question(question: AssessmentQuestion, *, reveal_answer: bool = False) -> dict:
    result = {
        "question_id": question.question_id,
        "concept_id": question.concept_id,
        "question_type": question.question_type,
        "question_text": question.question_text,
        "difficulty": question.difficulty,
        "marks": question.marks,
    }
    if question.options_json is not None:
        result["options"] = json.loads(question.options_json)
    if reveal_answer:
        result["correct_answer"] = question.correct_answer
        result["explanation"] = question.explanation
    return result


def _assessment_summary(assessment: Assessment) -> dict:
    return {
        "assessment_id": assessment.assessment_id,
        "lesson_id": assessment.lesson_id,
        "student_id": assessment.student_id,
        "title": assessment.title,
        "instructions": assessment.instructions,
        "total_questions": assessment.total_questions,
        "status": assessment.status,
        "created_at": assessment.created_at.isoformat(),
        "updated_at": assessment.updated_at.isoformat(),
    }


def create_assessment(db: Session, lesson_id: str, student_id: str, level: int | None = None) -> Assessment:
    """Create or return the student's lesson assessment with canonical question IDs."""
    try:
        lesson, content, source_level, concepts, is_global, _content_version = _resolve_source(db, student_id, lesson_id, level)
        existing = repositories.get_assessment_for_student_lesson(db, student_id, lesson_id)
        if existing is not None:
            # Assessment has one student/lesson identity and no separate level
            # column. For global lessons, the question rows are the persisted
            # source-level evidence; never reuse them for another requested level.
            if is_global:
                existing_questions = repositories.get_assessment_questions(db, existing.assessment_id)
                if len(existing_questions) != 5 or {
                    question.difficulty for question in existing_questions
                } != {str(source_level)}:
                    raise _error(
                        409,
                        "ASSESSMENT_LEVEL_CONFLICT",
                        "An assessment already exists for this lesson at a different or invalid level.",
                    )
            return existing
        proposals = generate_assessment_questions(content, concepts)
    except AssessmentQuestionGenerationError:
        db.rollback()
        raise _error(502, "ASSESSMENT_GENERATION_FAILED", "Assessment questions could not be generated and validated.") from None
    except AssessmentWorkflowError:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        # Keep provider details and persistence exception text out of API responses.
        from backend.ai.gemini_client import (
            GeminiAPIError, GeminiConfigurationError, GeminiMalformedResponseError,
            GeminiRateLimitError, GeminiTimeoutError,
        )
        if isinstance(exc, GeminiConfigurationError):
            raise _error(503, "AI_CONFIGURATION_ERROR", "Assessment generation is not configured.") from None
        if isinstance(exc, GroqConfigurationError):
            raise _error(503, "AI_CONFIGURATION_ERROR", "Assessment generation is not configured.") from None
        if isinstance(exc, GeminiRateLimitError):
            raise _error(503, "AI_RATE_LIMITED", "Assessment generation is temporarily rate limited.") from None
        if isinstance(exc, GroqRateLimitError):
            raise _error(503, "AI_RATE_LIMITED", "Assessment generation is temporarily rate limited.") from None
        if isinstance(exc, GeminiTimeoutError):
            raise _error(504, "AI_TIMEOUT", "Assessment generation timed out.") from None
        if isinstance(exc, GroqTimeoutError):
            raise _error(504, "AI_TIMEOUT", "Assessment generation timed out.") from None
        if isinstance(exc, (GeminiAPIError, GeminiMalformedResponseError, GroqAPIError)):
            raise _error(502, "AI_GENERATION_FAILED", "Assessment questions could not be generated.") from None
        if isinstance(exc, SQLAlchemyError):
            raise _error(500, "DATABASE_ERROR", "The assessment could not be saved.") from None
        raise

    by_name = {_normalize_name(item["name"]): item for item in concepts}
    if len(proposals) != 5 or any(_normalize_name(item["concept_name"]) not in by_name for item in proposals):
        db.rollback()
        raise _error(502, "ASSESSMENT_GENERATION_FAILED", "Assessment questions could not be generated and validated.")

    now = datetime.now(timezone.utc)
    try:
        with _write_transaction(db):
            current = repositories.get_assessment_for_student_lesson(db, student_id, lesson_id)
            if current is not None:
                return current
            # Recheck authorization/input after provider latency before writing.
            current_lesson, current_content, current_level, current_concepts, current_global, _ = _resolve_source(
                db, student_id, lesson_id, level
            )
            original_concepts = {
                _normalize_name(item["name"]): item.get("concept_id")
                for item in concepts
            }
            reloaded_concepts = {
                _normalize_name(item["name"]): item.get("concept_id")
                for item in current_concepts
            }
            if (current_content != content or current_level != source_level or current_global != is_global
                    or (not is_global and reloaded_concepts != original_concepts)):
                raise _error(409, "ASSESSMENT_INPUT_CHANGED", "Lesson content changed while the assessment was being prepared.")

            resolved_concepts: dict[str, Concept] = {}
            used_names = {_normalize_name(item["concept_name"]) for item in proposals}
            for name in sorted(used_names):
                source = by_name[name]
                concept = repositories.get_concept_by_name(db, name)
                if concept is None:
                    if not is_global:
                        raise _error(409, "ASSESSMENT_INPUT_CHANGED", "Lesson concept mappings changed while the assessment was being prepared.")
                    concept = repositories.create_concept(db, Concept(
                        concept_id=generate_concept_id(),
                        name=name,
                        description=source["description"],
                        difficulty=source["difficulty"],
                        created_at=now,
                        updated_at=now,
                    ))
                if is_global and not any(link.concept_id == concept.concept_id for link in repositories.get_lesson_concepts(db, lesson_id)):
                    repositories.create_lesson_concept(db, LessonConcept(
                        lesson_id=lesson_id,
                        concept_id=concept.concept_id,
                        importance=source["importance"],
                    ))
                resolved_concepts[name] = concept

            assessment = repositories.create_assessment(db, Assessment(
                assessment_id=generate_assessment_id(),
                lesson_id=lesson_id,
                student_id=student_id,
                title=f"{content['title']} Assessment",
                instructions="Answer all five questions. Your score is calculated after submission.",
                total_questions=5,
                status="READY",
                created_at=now,
                updated_at=now,
            ))
            for proposal in proposals:
                question = repositories.create_assessment_question(db, AssessmentQuestion(
                    question_id=generate_question_id(),
                    assessment_id=assessment.assessment_id,
                    concept_id=resolved_concepts[_normalize_name(proposal["concept_name"])].concept_id,
                    question_type=proposal["question_type"],
                    question_text=proposal["question_text"],
                    options_json=serialize_json(proposal["options"]) if proposal["options"] is not None else None,
                    correct_answer=proposal["correct_answer"],
                    explanation=proposal["explanation"],
                    difficulty=str(source_level),
                    marks=float(proposal["marks"]),
                    created_at=now,
                ))
            repositories.create_history_event(db, LearningHistory(
                history_id=generate_history_id(),
                student_id=student_id,
                event_type="ASSESSMENT_CREATED",
                entity_type="ASSESSMENT",
                entity_id=assessment.assessment_id,
                metadata_json=serialize_json({"lesson_id": lesson_id, "total_questions": 5}),
                created_at=now,
            ))
        return assessment
    except AssessmentWorkflowError:
        raise
    except IntegrityError:
        db.rollback()
        # A competing request may have created the student's assessment first.
        existing = repositories.get_assessment_for_student_lesson(db, student_id, lesson_id)
        if existing is not None:
            return existing
        raise _error(409, "ASSESSMENT_CONFLICT", "The assessment could not be created safely.") from None
    except SQLAlchemyError:
        db.rollback()
        raise _error(500, "DATABASE_ERROR", "The assessment could not be saved.") from None


def get_assessment(db: Session, student_id: str, assessment_id: str) -> dict:
    assessment = repositories.get_assessment(db, assessment_id)
    if assessment is None:
        raise _error(404, "ASSESSMENT_NOT_FOUND", "The assessment was not found.")
    if assessment.student_id != student_id:
        raise _error(403, "FORBIDDEN", "The requested assessment is not available.")
    questions = repositories.get_assessment_questions(db, assessment_id)
    return {"assessment": _assessment_summary(assessment), "questions": [_public_question(item) for item in questions]}


def create_attempt(db: Session, student_id: str, assessment_id: str) -> AssessmentAttempt:
    try:
        with _write_transaction(db):
            assessment = repositories.get_assessment(db, assessment_id)
            if assessment is None:
                raise _error(404, "ASSESSMENT_NOT_FOUND", "The assessment was not found.")
            if assessment.student_id != student_id:
                raise _error(403, "FORBIDDEN", "The requested assessment is not available.")
            attempts = repositories.get_assessment_attempts(db, assessment_id)
            active = next((item for item in attempts if item.status == "IN_PROGRESS"), None)
            if active is not None:
                return active
            attempt = repositories.create_assessment_attempt(db, AssessmentAttempt(
                attempt_id=generate_attempt_id(),
                assessment_id=assessment_id,
                student_id=student_id,
                attempt_number=max((item.attempt_number for item in attempts), default=0) + 1,
                score=None,
                percentage=None,
                status="IN_PROGRESS",
                started_at=datetime.now(timezone.utc),
                completed_at=None,
            ))
            repositories.create_history_event(db, LearningHistory(
                history_id=generate_history_id(),
                student_id=student_id,
                event_type="ASSESSMENT_STARTED",
                entity_type="ASSESSMENT_ATTEMPT",
                entity_id=attempt.attempt_id,
                metadata_json=serialize_json({"assessment_id": assessment_id, "attempt_number": attempt.attempt_number}),
                created_at=attempt.started_at,
            ))
        return attempt
    except AssessmentWorkflowError:
        raise
    except SQLAlchemyError:
        db.rollback()
        raise _error(500, "DATABASE_ERROR", "The assessment attempt could not be saved.") from None


def submit_attempt(db: Session, student_id: str, attempt_id: str, answers: list[dict]) -> dict:
    try:
        # Validate a complete answer set before starting writes.
        attempt = repositories.get_assessment_attempt(db, attempt_id)
        if attempt is None:
            raise _error(404, "ATTEMPT_NOT_FOUND", "The assessment attempt was not found.")
        if attempt.student_id != student_id:
            raise _error(403, "FORBIDDEN", "The requested assessment attempt is not available.")
        if attempt.status != "IN_PROGRESS":
            raise _error(409, "ATTEMPT_ALREADY_COMPLETED", "This assessment attempt has already been submitted.")
        now = datetime.now(timezone.utc)
        with _write_transaction(db):
            attempt = repositories.get_assessment_attempt(db, attempt_id)
            assessment = repositories.get_assessment(db, attempt.assessment_id) if attempt else None
            if attempt is None or attempt.student_id != student_id or assessment is None or assessment.student_id != student_id:
                raise _error(403, "FORBIDDEN", "The requested assessment attempt is not available.")
            if attempt.status != "IN_PROGRESS":
                raise _error(409, "ATTEMPT_ALREADY_COMPLETED", "This assessment attempt has already been submitted.")
            questions = repositories.get_assessment_questions(db, assessment.assessment_id)
            evaluated = evaluate_attempt(
                {"questions": [{
                    "question_id": item.question_id,
                    "concept_id": item.concept_id,
                    "question_type": item.question_type,
                    "correct_answer": item.correct_answer,
                    "explanation": item.explanation,
                    "marks": item.marks,
                } for item in questions]},
                answers,
            )
            answers_by_id = {row["question_id"]: row for row in evaluated["answers"]}
            for question in questions:
                item = answers_by_id[question.question_id]
                repositories.create_assessment_answer(db, AssessmentAnswer(
                    answer_id=generate_answer_id(),
                    attempt_id=attempt_id,
                    question_id=question.question_id,
                    student_answer=item["student_answer"],
                    is_correct=item["is_correct"],
                    score=item["score"],
                    feedback=item["feedback"],
                    evaluated_at=now,
                ))
            attempt.score = evaluated["score"]
            attempt.percentage = evaluated["percentage"]
            attempt.status = "COMPLETED"
            attempt.completed_at = now
            repositories.update_assessment_attempt(db, attempt)
            assessment.status = "COMPLETED"
            assessment.updated_at = now
            repositories.update_assessment(db, assessment)
            from backend.services.knowledge_service import update_knowledge_from_evidence
            for evidence in evaluated["concept_evidence"]:
                update_knowledge_from_evidence(
                    db,
                    student_id,
                    evidence["concept_id"],
                    evidence["evidence_score"],
                    evidence["observation_count"],
                    evidence["correct_count"],
                    evidence["source"],
                )
            repositories.create_history_event(db, LearningHistory(
                history_id=generate_history_id(),
                student_id=student_id,
                event_type="ASSESSMENT_ATTEMPT_COMPLETED",
                entity_type="ASSESSMENT_ATTEMPT",
                entity_id=attempt_id,
                metadata_json=serialize_json({
                    "assessment_id": assessment.assessment_id,
                    "attempt_number": attempt.attempt_number,
                    "score": evaluated["score"],
                    "percentage": evaluated["percentage"],
                }),
                created_at=now,
            ))
        return get_attempt(db, student_id, attempt_id)
    except AssessmentWorkflowError:
        raise
    except AssessmentEvaluationError:
        db.rollback()
        raise _error(400, "INVALID_ANSWERS", "Submit exactly one valid answer for each question.") from None
    except SQLAlchemyError:
        db.rollback()
        raise _error(500, "DATABASE_ERROR", "The assessment result could not be saved.") from None


def get_attempt(db: Session, student_id: str, attempt_id: str) -> dict:
    attempt = repositories.get_assessment_attempt(db, attempt_id)
    if attempt is None:
        raise _error(404, "ATTEMPT_NOT_FOUND", "The assessment attempt was not found.")
    if attempt.student_id != student_id:
        raise _error(403, "FORBIDDEN", "The requested assessment attempt is not available.")
    assessment = repositories.get_assessment(db, attempt.assessment_id)
    if assessment is None or assessment.student_id != student_id:
        raise _error(403, "FORBIDDEN", "The requested assessment attempt is not available.")
    questions = {item.question_id: item for item in repositories.get_assessment_questions(db, assessment.assessment_id)}
    answers = repositories.get_attempt_answers(db, attempt_id)
    reveal = attempt.status == "COMPLETED"
    result_answers = []
    for answer in answers:
        question = questions.get(answer.question_id)
        if question is None:
            continue
        row = {
            "answer_id": answer.answer_id,
            "question_id": answer.question_id,
            "concept_id": question.concept_id,
            "question_type": question.question_type,
            "question_text": question.question_text,
            "student_answer": answer.student_answer,
            "is_correct": answer.is_correct,
            "score": answer.score,
            "feedback": answer.feedback,
            "marks": question.marks,
        }
        if question.options_json is not None:
            row["options"] = json.loads(question.options_json)
        if reveal:
            row["correct_answer"] = question.correct_answer
            row["explanation"] = question.explanation
        result_answers.append(row)
    return {
        "attempt": {
            "attempt_id": attempt.attempt_id,
            "assessment_id": attempt.assessment_id,
            "student_id": attempt.student_id,
            "attempt_number": attempt.attempt_number,
            "score": attempt.score,
            "percentage": attempt.percentage,
            "status": attempt.status,
            "started_at": attempt.started_at.isoformat(),
            "completed_at": attempt.completed_at.isoformat() if attempt.completed_at else None,
        },
        "assessment": _assessment_summary(assessment),
        "answers": result_answers,
    }


def get_assessment_history(db: Session, student_id: str) -> list[dict]:
    rows = repositories.get_student_assessment_history(db, student_id)
    return [{
        "assessment_id": assessment.assessment_id,
        "lesson_id": assessment.lesson_id,
        "lesson_title": lesson.title,
        "assessment_title": assessment.title,
        "attempt_id": attempt.attempt_id,
        "attempt_number": attempt.attempt_number,
        "score": attempt.score,
        "percentage": attempt.percentage,
        "status": attempt.status,
        "started_at": attempt.started_at.isoformat(),
        "completed_at": attempt.completed_at.isoformat() if attempt.completed_at else None,
    } for assessment, attempt, lesson in rows]
