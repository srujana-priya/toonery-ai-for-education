const LABELS = {
  QUEUED: "Queued", PLANNING: "Planning lesson visuals", RENDERING_SCENE_PREVIEWS: "Preparing scene previews",
  SCENES_RENDERED: "Scene previews ready", GENERATING_AUDIO: "Generating narration audio",
  RENDERING_SCENES: "Rendering scenes", GENERATING_SUBTITLES: "Preparing subtitles",
  ASSEMBLING: "Synchronizing and assembling video", COMPLETED: "Video ready", FAILED: "Generation failed",
};

export default function VideoStatus({ job, notice, error, onRefresh }) {
  if (!job) return null;
  const label = LABELS[job.status] || job.status;
  const percent = Number.isFinite(job.progress_percent) ? Math.max(0, Math.min(100, job.progress_percent)) : null;
  return <section className="status-card" aria-live="polite">
    <div className="status-heading"><div><p className="eyebrow">Video generation</p><h2>{label}</h2></div><span className={`status-dot ${job.status === "FAILED" ? "failed" : job.status === "COMPLETED" ? "done" : "active"}`} /></div>
    {percent !== null && <><div className="progress-track" role="progressbar" aria-label="Video generation progress" aria-valuemin="0" aria-valuemax="100" aria-valuenow={percent}><span style={{ width: `${percent}%` }} /></div><p className="muted">{percent}% reported by the server</p></>}
    {notice && <p className="notice">{notice}</p>}{error && <p className="alert" role="alert">{error}</p>}
    {job.status === "FAILED" && job.error_message && <p className="alert" role="alert">{job.error_message}</p>}
    {job.status !== "COMPLETED" && <button className="secondary-button" onClick={onRefresh}>Refresh status</button>}
  </section>;
}
