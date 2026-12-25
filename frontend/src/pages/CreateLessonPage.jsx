import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { lessonApi } from "../api/lessonApi.js";
import { useAuth } from "../hooks/useAuth.js";
import "../styles/lesson-generation.css";

const RETRYABLE_FAILURES = new Set(["AI_GENERATION_FAILED", "VALIDATION_FAILED"]);

function failureState(error) {
  if (error?.status === 401) return "auth";
  if (error?.status === 0 || error?.code === "DATABASE_ERROR" || error?.code === "NETWORK_ERROR"
      || (error?.status >= 500 && error?.code !== "AI_GENERATION_FAILED")) return "uncertain";
  if (RETRYABLE_FAILURES.has(error?.code)) return "retryable";
  return "correctable";
}

export default function CreateLessonPage() {
  const navigate = useNavigate();
  const { logout } = useAuth();
  const [form, setForm] = useState({ topic: "", level: "1", student_input: "", notes: "" });
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState(null);
  const [failureKind, setFailureKind] = useState("");

  function update(field, value) {
    setForm((current) => ({ ...current, [field]: value }));
    if (failureKind !== "uncertain") {
      setError(null);
      setFailureKind("");
    }
  }

  async function submit(event) {
    event.preventDefault();
    if (submitting || failureKind === "uncertain") return;
    setSubmitting(true);
    setError(null);
    setFailureKind("");
    const request = {
      topic: form.topic.trim(),
      level: Number(form.level),
      student_input: form.student_input.trim() || null,
      notes: form.notes.trim() || null,
    };
    try {
      const result = await lessonApi.generateLesson(request);
      if (typeof result?.lesson_id !== "string" || !result.lesson_id) {
        const malformed = new Error("The server accepted the request but did not return a lesson ID.");
        malformed.code = "UNKNOWN_OUTCOME";
        malformed.status = 0;
        throw malformed;
      }
      navigate(`/app/lessons/${encodeURIComponent(result.lesson_id)}`, { replace: true });
    } catch (cause) {
      setError(cause?.message || "The lesson request could not be completed.");
      setFailureKind(failureState(cause));
    } finally {
      setSubmitting(false);
    }
  }

  async function returnToSignIn() {
    try { await logout(); } catch { /* AuthContext clears the local session even if logout is unreachable. */ }
    navigate("/login", { replace: true });
  }

  return <section className="lesson-generation-page">
    <Link to="/app/dashboard">← Dashboard</Link>
    <header className="lesson-generation-heading">
      <p className="eyebrow">A lesson shaped around your question</p>
      <h1>Create a lesson</h1>
      <p>Choose a topic and level. WH will generate and validate a lesson, save it to your private library, and open it for you.</p>
    </header>

    <form className="lesson-generation-form" onSubmit={submit} aria-busy={submitting}>
      <label>Topic
        <input name="topic" required value={form.topic} onChange={(event) => update("topic", event.target.value)} disabled={submitting || failureKind === "uncertain"} />
      </label>
      <label>Learning level
        <select name="level" required value={form.level} onChange={(event) => update("level", event.target.value)} disabled={submitting || failureKind === "uncertain"}>
          <option value="1">1 · Beginner</option>
          <option value="2">2 · College / technical</option>
          <option value="3">3 · Advanced / deep</option>
        </select>
      </label>
      <label>What are you trying to understand? <span className="muted">Optional</span>
        <textarea name="student_input" rows="4" value={form.student_input} onChange={(event) => update("student_input", event.target.value)} disabled={submitting || failureKind === "uncertain"} />
      </label>
      <label>Anything else WH should keep in mind? <span className="muted">Optional</span>
        <textarea name="notes" rows="3" value={form.notes} onChange={(event) => update("notes", event.target.value)} disabled={submitting || failureKind === "uncertain"} />
      </label>

      {error && <div className="alert lesson-generation-error" role="alert">
        <p>{error}</p>
        {failureKind === "uncertain" && <p>The request may have been saved. Check your saved lessons before starting another request.</p>}
        {failureKind === "auth" && <button className="secondary-button" type="button" onClick={returnToSignIn}>Sign in again</button>}
        {failureKind === "uncertain" && <Link className="secondary-button inline-button" to="/app/dashboard">Check saved lessons</Link>}
      </div>}

      <button className="primary-button" type="submit" disabled={submitting || failureKind === "uncertain"}>
        {submitting ? "Generating and saving…" : failureKind === "retryable" ? "Try generation again" : "Generate lesson"}
      </button>
      {submitting && <p role="status">WH is generating and validating your lesson. Keep this page open.</p>}
    </form>
  </section>;
}
