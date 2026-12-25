import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { assessmentApi } from "../api/assessmentApi.js";
import { useAuth } from "../hooks/useAuth.js";

export default function AssessmentHistoryPage() {
  const { student } = useAuth();
  const [attempts, setAttempts] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let alive = true;
    if (student?.student_id) assessmentApi.getAssessmentHistory(student.student_id).then((rows) => { if (alive) setAttempts(rows); }).catch((cause) => { if (alive) setError(cause.message); });
    return () => { alive = false; };
  }, [student?.student_id]);
  if (error) return <p className="alert" role="alert">{error}</p>;
  if (attempts === null) return <p role="status">Loading assessment history…</p>;
  return <section className="assessment-history">
    <p className="eyebrow">Your learning record</p><h1>Assessment history</h1>
    {!attempts.length ? <p className="empty-state">No assessment attempts yet. Open a lesson to begin.</p> : <ol className="lesson-list">
      {attempts.map((item) => <li key={item.attempt_id}>
        <div className="attempt-history-copy"><strong>{item.lesson_title} · {item.assessment_title}</strong><small>Attempt {item.attempt_number} · {item.status}</small></div>
        {item.status === "COMPLETED" ? <><span>{item.score} points · {Number(item.percentage).toFixed(1)}%</span><Link to={`/app/attempts/${item.attempt_id}`}>Review</Link></> : <span>In progress</span>}
      </li>)}
    </ol>}
  </section>;
}
