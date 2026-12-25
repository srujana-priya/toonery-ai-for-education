import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import AssessmentHeader from "../components/assessment/AssessmentHeader.jsx";
import AssessmentProgress from "../components/assessment/AssessmentProgress.jsx";
import QuestionCard from "../components/assessment/QuestionCard.jsx";
import { useAssessment } from "../hooks/useAssessment.js";

export default function AssessmentPage() {
  const { lessonId } = useParams();
  const navigate = useNavigate();
  const { lesson, assessment, attempt, loading, busy, error, prepare, start, submit } = useAssessment(lessonId);
  const [level, setLevel] = useState("1");
  const [answers, setAnswers] = useState({});
  const questions = assessment?.questions || [];
  const answered = questions.filter((question) => typeof answers[question.question_id] === "string" && answers[question.question_id].trim()).length;

  async function begin() {
    const active = await start();
    if (active?.attempt?.status === "IN_PROGRESS") setAnswers({});
  }

  async function onSubmit(event) {
    event.preventDefault();
    if (answered !== questions.length) return;
    const result = await submit(questions.map((question) => ({ question_id: question.question_id, student_answer: answers[question.question_id] })));
    if (result?.attempt?.status === "COMPLETED") navigate(`/app/attempts/${result.attempt.attempt_id}`);
  }

  if (loading) return <p role="status">Loading lesson assessment…</p>;
  if (!lesson) return <section><p className="alert" role="alert">{error || "This lesson is unavailable."}</p><Link to="/app/courses">Return to courses</Link></section>;

  return <section className="assessment-page">
    <Link to={`/app/lessons/${lessonId}`}>← Back to lesson</Link>
    <AssessmentHeader assessment={assessment?.assessment} />
    {!assessment && <div className="content-card assessment-prepare">
      <p>{lesson.level == null ? "Choose a learning level for this curated lesson before WH prepares its assessment." : `Questions will use the saved lesson content at level ${lesson.level}.`}</p>
      {lesson.level == null && <label className="level-select">Learning level
        <select value={level} onChange={(event) => setLevel(event.target.value)}><option value="1">1 · Beginner</option><option value="2">2 · College / technical</option><option value="3">3 · Advanced</option></select>
      </label>}
      <button className="primary-button" disabled={busy} onClick={() => prepare(lesson.level == null ? Number(level) : undefined)}>{busy ? "Preparing…" : "Prepare assessment"}</button>
    </div>}
    {assessment && !attempt && <div className="content-card assessment-prepare">
      <p>This assessment has {assessment.questions.length} questions. Previous attempts remain available in your history.</p>
      <button className="primary-button" disabled={busy} onClick={begin}>{busy ? "Starting…" : assessment.assessment.status === "COMPLETED" ? "Start another attempt" : "Start assessment"}</button>
    </div>}
    {attempt?.attempt.status === "IN_PROGRESS" && <form className="assessment-form" onSubmit={onSubmit}>
      <AssessmentProgress answered={answered} total={questions.length} />
      {questions.map((question, index) => <QuestionCard key={question.question_id} question={question} index={index} value={answers[question.question_id] || ""} onChange={(value) => setAnswers((current) => ({ ...current, [question.question_id]: value }))} />)}
      <button className="primary-button" type="submit" disabled={busy || answered !== questions.length}>{busy ? "Submitting…" : "Submit answers"}</button>
    </form>}
    {error && <p className="alert" role="alert">{error}</p>}
    <Link to="/app/assessments/history">View assessment history</Link>
  </section>;
}
