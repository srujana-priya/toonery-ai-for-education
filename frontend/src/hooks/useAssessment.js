import { useCallback, useEffect, useRef, useState } from "react";
import { assessmentApi } from "../api/assessmentApi.js";
import { lessonApi } from "../api/lessonApi.js";

export function useAssessment(lessonId) {
  const [lesson, setLesson] = useState(null);
  const [assessment, setAssessment] = useState(null);
  const [attempt, setAttempt] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const mounted = useRef(true);
  const inFlight = useRef(false);

  useEffect(() => {
    mounted.current = true;
    let alive = true;
    setLoading(true);
    lessonApi.getLesson(lessonId)
      .then((value) => { if (alive) setLesson(value); })
      .catch((cause) => { if (alive) setError(cause.message); })
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; mounted.current = false; };
  }, [lessonId]);

  const run = useCallback(async (operation) => {
    if (inFlight.current) return null;
    inFlight.current = true;
    setBusy(true); setError("");
    try { return await operation(); }
    catch (cause) { if (mounted.current) setError(cause.message); return null; }
    finally { inFlight.current = false; if (mounted.current) setBusy(false); }
  }, []);

  const prepare = useCallback((level) => run(async () => {
    if (!lesson) return null;
    const created = await assessmentApi.createAssessment(lessonId, level);
    const value = await assessmentApi.getAssessment(created.assessment_id);
    if (mounted.current) setAssessment(value);
    return value;
  }), [lesson, lessonId, run]);

  const start = useCallback(() => run(async () => {
    if (!assessment) return null;
    const value = await assessmentApi.startAssessment(assessment.assessment.assessment_id);
    const details = await assessmentApi.getAttempt(value.attempt_id);
    if (mounted.current) setAttempt(details);
    return details;
  }), [assessment, run]);

  const submit = useCallback((answers) => run(async () => {
    if (!attempt) return null;
    await assessmentApi.submitAssessment(attempt.attempt.attempt_id, answers);
    const result = await assessmentApi.getAttempt(attempt.attempt.attempt_id);
    if (mounted.current) setAttempt(result);
    return result;
  }), [attempt, run]);

  return { lesson, assessment, attempt, loading, busy, error, setError, prepare, start, submit };
}
