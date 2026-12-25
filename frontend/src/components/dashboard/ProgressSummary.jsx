export default function ProgressSummary({ progress }) {
  if (!progress) return null;
  return <div className="progress-summary-grid" aria-label="Learning progress summary">
    <article className="progress-stat"><span>Lessons completed</span><strong>{progress.completed_lessons} / {progress.available_lessons}</strong><small>{Number(progress.completion_percent).toFixed(1)}% of available lessons</small></article>
    <article className="progress-stat"><span>Assessments completed</span><strong>{progress.completed_assessments} / {progress.available_assessments}</strong><small>{Number(progress.assessment_completion_percent).toFixed(1)}% of prepared assessments</small></article>
    <article className="progress-stat"><span>Completed attempts</span><strong>{progress.completed_attempts}</strong><small>{progress.in_progress_attempts} in progress</small></article>
    <article className="progress-stat"><span>Validated videos</span><strong>{progress.completed_videos}</strong><small>Final-validated lesson videos</small></article>
  </div>;
}
