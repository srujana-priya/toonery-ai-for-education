import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { assessmentApi } from "../api/assessmentApi.js";
import FeedbackList from "../components/results/FeedbackList.jsx";
import ScoreSummary from "../components/results/ScoreSummary.jsx";

export default function ResultsPage() {
  const { attemptId } = useParams();
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let alive = true;
    assessmentApi.getAttempt(attemptId).then((value) => { if (alive) setResult(value); }).catch((cause) => { if (alive) setError(cause.message); });
    return () => { alive = false; };
  }, [attemptId]);
  if (error) return <section><p className="alert" role="alert">{error}</p><Link to="/app/assessments/history">Assessment history</Link></section>;
  if (!result) return <p role="status">Loading assessment results…</p>;
  if (result.attempt.status !== "COMPLETED") return <section><p className="notice">This attempt has not been submitted yet.</p><Link to={`/app/lessons/${result.assessment.lesson_id}/assessment`}>Return to assessment</Link></section>;
  return <section className="results-page">
    <Link to={`/app/lessons/${result.assessment.lesson_id}`}>← Back to lesson</Link>
    <ScoreSummary attempt={result.attempt} />
    <h2>{result.assessment.title}</h2>
    <FeedbackList answers={result.answers} />
    <nav className="result-actions" aria-label="Result actions">
      <Link className="primary-button" to={`/app/lessons/${result.assessment.lesson_id}/assessment`}>Try again</Link>
      <Link className="secondary-button" to="/app/assessments/history">View all attempts</Link>
      <Link className="secondary-button" to="/app/knowledge">View updated knowledge</Link>
    </nav>
  </section>;
}
