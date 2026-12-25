import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { lessonApi } from "../api/lessonApi.js";
import { videoApi } from "../api/videoApi.js";
import { useVideo } from "../hooks/useVideo.js";
import VideoStatus from "../components/video/VideoStatus.jsx";
import { progressApi } from "../api/progressApi.js";
import { useAuth } from "../hooks/useAuth.js";

export default function VideoPage() {
  const { lessonId } = useParams(); const [lesson, setLesson] = useState(null); const [lessonError, setLessonError] = useState("");
  const { student } = useAuth(); const [progressMessage, setProgressMessage] = useState("");
  const [level, setLevel] = useState("1"); const { job, empty, loading, submitting, error, notice, create, refresh } = useVideo(lessonId);
  useEffect(() => { let alive = true; lessonApi.getLesson(lessonId).then((item) => { if (!alive) return; setLesson(item); if (item.level) setLevel(String(item.level)); }).catch((e) => alive && setLessonError(e.message)); return () => { alive = false; }; }, [lessonId]);
  async function recordPlaybackComplete() {
    if (!student?.student_id) return;
    try {
      await progressApi.updateLessonProgress(student.student_id, lessonId, {
        video_watched: true, video_completed: true, assessment_completed: false, progress_percent: 50,
      });
      setProgressMessage("Video completion saved to your lesson progress.");
    } catch (cause) { setProgressMessage(cause.message); }
  }
  if (lessonError) return <p className="alert" role="alert">{lessonError}</p>;
  return <section className="video-page">
    <Link to={`/app/lessons/${lessonId}`}>← Back to lesson</Link>
    <p className="eyebrow">Lesson video</p><h1>{lesson?.title || "Video generation"}</h1>
    {loading && <p role="status">Checking video status…</p>}
    {!loading && empty && <div className="content-card"><h2>Ready when you are</h2><p>WH will create a narrated video from this saved lesson. Generation may take a few minutes.</p>
      {lesson?.level == null && <label className="level-select">Choose a learning level<select value={level} onChange={(e) => setLevel(e.target.value)}><option value="1">1 · Beginner</option><option value="2">2 · College / technical</option><option value="3">3 · Advanced</option></select></label>}
      <button className="primary-button" disabled={submitting || !lesson} onClick={() => create(lesson?.level == null ? Number(level) : undefined)}>{submitting ? "Starting video…" : "Generate video"}</button>
      {error && <p className="alert" role="alert">{error}</p>}
    </div>}
    {!loading && job && <VideoStatus job={job} notice={notice} error={error} onRefresh={refresh} />}
    {!loading && job?.status === "FAILED" && <button className="primary-button" disabled={submitting} onClick={() => create(lesson?.level == null ? Number(level) : undefined)}>{submitting ? "Retrying…" : "Try again"}</button>}
    {!loading && job?.status === "COMPLETED" && <div className="player-card"><video controls playsInline preload="metadata" aria-label={`Video lesson: ${lesson?.title || "WH lesson"}`} src={videoApi.getVideoMediaUrl(lessonId)} onEnded={recordPlaybackComplete} />
      <p className="muted">Captions are included in the video. You can also download the synchronized subtitle file.</p>
      {progressMessage && <p className="notice" role="status">{progressMessage}</p>}
      <a className="secondary-button inline-button" href={videoApi.getSubtitlesUrl(lessonId)}>Download subtitles (.srt)</a>
    </div>}
    {!loading && !empty && !job && error && !lessonError && <p className="alert" role="alert">{error}</p>}
  </section>;
}
