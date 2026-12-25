import { Link } from "react-router-dom";

export default function CurrentLearning({ courses = [], learningPaths = [], currentLearning }) {
  return <section className="dashboard-panel" aria-labelledby="current-learning-title">
    <div className="section-heading"><div><p className="eyebrow">Curriculum</p><h2 id="current-learning-title">Learning paths</h2></div></div>
    {currentLearning && <p className="notice dashboard-current">
      {currentLearning.state === "IN_PROGRESS" ? "Continue" : currentLearning.state === "NEXT" ? "Up next" : "Last activity"}: {currentLearning.course_title ? `${currentLearning.course_title} · ` : ""}
      <Link to={`/app/lessons/${currentLearning.lesson_id}`}>{currentLearning.lesson_title}</Link>
    </p>}
    {!learningPaths.length && <p className="empty-state">No learning paths are currently available.</p>}
    {!!learningPaths.length && <div className="dashboard-path-grid">{learningPaths.map((path) => <article className="dashboard-path" key={path.learning_path_id}>
      <p className="eyebrow">{path.course_title}</p><h3>{path.title}</h3>
      <p>{path.completed_required_lessons} of {path.total_required_lessons} required lessons complete</p>
      {path.completion_percent === null ? <p className="muted">No required lessons are defined for this path.</p> : <div className="progress-track" role="progressbar" aria-label={`${path.title} progress`} aria-valuenow={path.completion_percent} aria-valuemin="0" aria-valuemax="100"><span style={{ width: `${path.completion_percent}%` }} /></div>}
      {path.next_lesson && <Link className="dashboard-next-link" to={`/app/lessons/${path.next_lesson.lesson_id}`}>Next required: {path.next_lesson.title}</Link>}
    </article>)}</div>}
    {!!courses.length && <p className="muted dashboard-course-count">{courses.length} available course{courses.length === 1 ? "" : "s"}</p>}
  </section>;
}
