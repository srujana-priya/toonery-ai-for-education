import { useEffect, useState } from "react";
import { progressApi } from "../../api/progressApi.js";

export default function LessonProgress({ studentId, lessonId }) {
  const [progress, setProgress] = useState(null);
  const [error, setError] = useState("");
  const [refreshKey, setRefreshKey] = useState(0);
  useEffect(() => {
    let active = true;
    progressApi.getLessonProgress(studentId, lessonId)
      .then((value) => active && setProgress(value))
      .catch((cause) => active && setError(cause.message));
    return () => { active = false; };
  }, [studentId, lessonId, refreshKey]);
  return <section className="lesson-progress" aria-label="Lesson progress">
    <h2>Progress</h2>
    {error && <div className="alert" role="alert"><p>{error}</p><button type="button" className="secondary-button" onClick={() => { setError(""); setProgress(null); setRefreshKey((key) => key + 1); }}>Try again</button></div>}
    {!error && !progress && <p role="status">Loading lesson progress…</p>}
    {progress && <><div className="progress-track" role="progressbar" aria-valuenow={progress.progress_percent} aria-valuemin="0" aria-valuemax="100"><span style={{ width: `${progress.progress_percent}%` }} /></div>
      <p>{progress.status.replaceAll("_", " ")} · {progress.progress_percent}%</p>
      <ul><li>Validated video watched: {progress.video_watched ? "Yes" : "No"}</li><li>Assessment completed: {progress.assessment_completed ? "Yes" : "No"}</li></ul>
    </>}
  </section>;
}
