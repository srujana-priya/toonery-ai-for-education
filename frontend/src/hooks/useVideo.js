import { useCallback, useEffect, useRef, useState } from "react";
import { videoApi } from "../api/videoApi.js";

const TERMINAL = new Set(["COMPLETED", "FAILED"]);
const POLL_INTERVAL_MS = 2500;
const MAX_POLLS = 120;

export function useVideo(lessonId) {
  const [job, setJob] = useState(null);
  const [empty, setEmpty] = useState(false);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const timer = useRef(null);
  const mounted = useRef(true);
  const pollCount = useRef(0);
  const requestInFlight = useRef(false);

  const clearTimer = useCallback(() => {
    if (timer.current !== null) window.clearTimeout(timer.current);
    timer.current = null;
  }, []);

  const poll = useCallback(async (jobId) => {
    clearTimer();
    if (requestInFlight.current) return;
    if (!mounted.current || pollCount.current >= MAX_POLLS) {
      if (mounted.current) setNotice("Automatic status checks paused. Refresh status to continue checking.");
      return;
    }
    pollCount.current += 1;
    requestInFlight.current = true;
    let shouldPollAgain = true;
    try {
      const latest = await videoApi.getGenerationJob(jobId);
      if (!mounted.current) return;
      setJob(latest);
      if (TERMINAL.has(latest.status)) shouldPollAgain = false;
    } catch (cause) {
      if (!mounted.current) return;
      setError(cause.message);
    } finally {
      requestInFlight.current = false;
      if (mounted.current && shouldPollAgain) {
        timer.current = window.setTimeout(() => { timer.current = null; poll(jobId); }, POLL_INTERVAL_MS);
      }
    }
  }, [clearTimer]);

  const refresh = useCallback(async () => {
    if (requestInFlight.current) return;
    clearTimer(); setError(""); setNotice(""); pollCount.current = 0;
    requestInFlight.current = true;
    try {
      const status = await videoApi.getVideoStatus(lessonId);
      if (!mounted.current) return;
      setEmpty(false);
      requestInFlight.current = false;
      await poll(status.generation_job_id);
    } catch (cause) {
      if (!mounted.current) return;
      if (cause.status === 404 && cause.code === "VIDEO_NOT_FOUND") { setEmpty(true); setJob(null); }
      else setError(cause.message);
    } finally { requestInFlight.current = false; if (mounted.current) setLoading(false); }
  }, [clearTimer, lessonId, poll]);

  useEffect(() => {
    mounted.current = true;
    refresh();
    return () => { mounted.current = false; clearTimer(); };
  }, [clearTimer, refresh]);

  const create = useCallback(async (level) => {
    if (requestInFlight.current) return;
    setSubmitting(true); setError(""); setNotice(""); clearTimer(); pollCount.current = 0;
    let created;
    try {
      requestInFlight.current = true;
      created = await videoApi.createVideoGeneration(lessonId, level);
      setJob(created); setEmpty(false);
    } catch (cause) {
      if (cause.code === "ACTIVE_VIDEO_JOB_EXISTS") {
        requestInFlight.current = false;
        await refresh();
        if (mounted.current) setNotice("A video job is already active. Reconnecting to its status.");
      } else setError(cause.message);
    } finally { requestInFlight.current = false; if (mounted.current) setSubmitting(false); }
    if (created && mounted.current) await poll(created.generation_job_id);
  }, [clearTimer, lessonId, poll, refresh]);

  return { job, empty, loading, submitting, error, notice, create, refresh };
}
