"""Deterministic, server-owned assessment scoring."""
from __future__ import annotations

import math


class AssessmentEvaluationError(ValueError):
    """The assessment or submitted answer set cannot be evaluated safely."""


def _normalize_text(value: str) -> str:
    return " ".join(value.strip().casefold().split())


def evaluate_attempt(assessment: dict, answers: list[dict]) -> dict:
    """Score one complete answer set against persisted question answers.

    Text answers use trimmed/collapsed whitespace and case-insensitive comparison.
    CODE_OUTPUT is trimmed only and remains case-sensitive. Scoring is full-or-zero.
    """
    questions = assessment.get("questions") if isinstance(assessment, dict) else None
    if not isinstance(questions, list) or len(questions) != 5 or not isinstance(answers, list):
        raise AssessmentEvaluationError("A complete five-question assessment is required.")
    by_id: dict[str, dict] = {}
    try:
        for question in questions:
            question_id = question["question_id"]
            marks = question["marks"]
            if not isinstance(question_id, str) or question_id in by_id:
                raise ValueError
            if isinstance(marks, bool) or not isinstance(marks, (int, float)) or not math.isfinite(marks) or marks <= 0:
                raise ValueError
            by_id[question_id] = question
        if len(answers) != len(by_id):
            raise ValueError
        submitted: dict[str, str] = {}
        for answer in answers:
            question_id = answer["question_id"]
            value = answer["student_answer"]
            if question_id not in by_id or question_id in submitted or not isinstance(value, str) or not value.strip():
                raise ValueError
            submitted[question_id] = value
        if set(submitted) != set(by_id):
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise AssessmentEvaluationError("The answer set must contain one valid answer per question.") from None

    evaluated = []
    by_concept: dict[str, dict[str, float | int]] = {}
    total_score = 0.0
    total_marks = 0.0
    for question in questions:
        question_id = question["question_id"]
        student_answer = submitted[question_id]
        question_type = question["question_type"]
        correct_answer = question["correct_answer"]
        if not isinstance(correct_answer, str) or not isinstance(question.get("concept_id"), str):
            raise AssessmentEvaluationError("A persisted question is invalid.")
        if question_type == "CODE_OUTPUT":
            is_correct = student_answer.strip() == correct_answer.strip()
        else:
            is_correct = _normalize_text(student_answer) == _normalize_text(correct_answer)
        marks = float(question["marks"])
        score = marks if is_correct else 0.0
        total_score += score
        total_marks += marks
        concept_id = question["concept_id"]
        evidence = by_concept.setdefault(concept_id, {"earned": 0.0, "available": 0.0, "observations": 0, "correct": 0})
        evidence["earned"] += score
        evidence["available"] += marks
        evidence["observations"] += 1
        evidence["correct"] += int(is_correct)
        evaluated.append({
            "question_id": question_id,
            "concept_id": concept_id,
            "student_answer": student_answer,
            "is_correct": is_correct,
            "score": score,
            "feedback": "Correct." if is_correct else f"Review the explanation: {question['explanation']}",
        })
    if total_marks <= 0:
        raise AssessmentEvaluationError("The assessment has no available marks.")
    concept_evidence = [
        {
            "concept_id": concept_id,
            "evidence_score": round(float(values["earned"]) / float(values["available"]), 4),
            "observation_count": int(values["observations"]),
            "correct_count": int(values["correct"]),
            "source": "ASSESSMENT",
        }
        for concept_id, values in sorted(by_concept.items())
    ]
    return {
        "score": round(total_score, 4),
        "percentage": round(total_score / total_marks * 100.0, 2),
        "total_marks": total_marks,
        "answers": evaluated,
        "concept_evidence": concept_evidence,
    }
