import { useCallback, useEffect, useState } from "react";
import { progressApi } from "../api/progressApi.js";
import ProgressSummary from "../components/dashboard/ProgressSummary.jsx";
import { useAuth } from "../hooks/useAuth.js";
import "../styles/progress.css";

export default function ProgressPage() {
  const { student } = useAuth();
  const [progress, setProgress] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    if (!student?.student_id) return;
    setLoading(true); setError("");
    try { setProgress(await progressApi.getStudentProgress(student.student_id)); }
    catch (cause) { setError(cause.message); }
    finally { setLoading(false); }
  }, [student?.student_id]);
  useEffect(() => { load(); }, [load]);
  return <section className="progress-page">
    <header className="progress-heading"><div><p className="eyebrow">Your learning record</p><h1>Progress</h1><p>Counts come from lessons available to you and persisted assessment/video records.</p></div>
      <button type="button" className="secondary-button" disabled={loading} onClick={load}>Refresh</button></header>
    {loading && <p role="status">Loading your progress…</p>}
    {!loading && error && <div className="alert" role="alert"><p>{error}</p><button type="button" className="secondary-button" onClick={load}>Try again</button></div>}
    {!loading && !error && progress && (progress.available_lessons === 0
      ? <p className="empty-state">No lessons are currently available for your account.</p>
      : <ProgressSummary progress={progress} />)}
  </section>;
}
