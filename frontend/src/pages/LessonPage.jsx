import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { lessonApi } from "../api/lessonApi.js";
import { useAuth } from "../hooks/useAuth.js";
import LessonProgress from "../components/lesson/LessonProgress.jsx";

function TextList({ title, items }) {
  if (!Array.isArray(items) || !items.length) return null;
  return <section className="lesson-section"><h2>{title}</h2><ul>{items.map((item, index) => <li key={index}>{typeof item === "string" ? item : JSON.stringify(item)}</li>)}</ul></section>;
}

export default function LessonPage() {
  const { lessonId } = useParams(); const navigate = useNavigate();
  const [lesson, setLesson] = useState(null); const [error, setError] = useState("");
  const [level, setLevel] = useState(1); const [personalizing, setPersonalizing] = useState(false);
  const { student } = useAuth();
  useEffect(() => { let alive = true; setLesson(null); setError(""); lessonApi.getLesson(lessonId).then((item) => { if (alive) { setLesson(item); if ([1, 2, 3].includes(item.level)) setLevel(item.level); } }).catch((e) => alive && setError(e.message)); return () => { alive = false; }; }, [lessonId]);
  async function resolveCurriculumLevel(event) {
    event.preventDefault();
    const sourceId = lesson?.source_curriculum_lesson_id || (lesson?.student_id === null ? lesson.lesson_id : null);
    if (!sourceId) return;
    setPersonalizing(true); setError("");
    try {
      const result = await lessonApi.personalizeCurriculumLesson(sourceId, level);
      setLesson(result.lesson);
      navigate(`/app/lessons/${encodeURIComponent(result.lesson.lesson_id)}`);
    } catch (e) { setError(e.message || "The lesson could not be prepared. Please try again."); }
    finally { setPersonalizing(false); }
  }
  if (!lesson) return error ? <p className="alert" role="alert">{error}</p> : <p role="status">Loading lesson…</p>;
  const content = lesson.lesson_json;
  const sourceCurriculumId = lesson.source_curriculum_lesson_id || (lesson.student_id === null ? lesson.lesson_id : null);
  const needsTheory = !content;
  return <article className="lesson-view"><Link to="/app/courses">← Courses</Link><p className="eyebrow">{lesson.topic}{lesson.level ? ` · Level ${lesson.level}` : " · Curriculum lesson"}</p><h1>{lesson.title}</h1>
    {lesson.objective && <section className="lesson-section"><h2>Objective</h2><p>{lesson.objective}</p></section>}
    {content ? <><section className="lesson-section"><h2>Explanation</h2><p className="lesson-copy">{content.explanation}</p></section>
      <TextList title="Prerequisites" items={content.prerequisites} /><TextList title="Concepts" items={content.concepts?.map((concept) => `${concept.name}: ${concept.description}`)} />
      <TextList title="Examples" items={content.examples} /><TextList title="Important points" items={content.important_points} /></> : <>
        <p className="empty-state">Choose a learning level to prepare your private lesson theory.</p>
        {sourceCurriculumId && <form className="curriculum-personalization" onSubmit={resolveCurriculumLevel}>
          <label htmlFor="curriculum-level">Learning level</label>
          <select id="curriculum-level" value={level} onChange={(event) => setLevel(Number(event.target.value))}>
            <option value={1}>Level 1 · Beginner</option><option value={2}>Level 2 · Technical</option><option value={3}>Level 3 · Advanced</option>
          </select>
          <button className="primary-button" type="submit" disabled={personalizing}>
            {personalizing ? "Preparing your lesson…" : "Open my lesson"}
          </button>
          {personalizing && <p role="status">Validating or generating your level-specific theory…</p>}
        </form>}
      </>}
    {content && sourceCurriculumId && <form className="curriculum-personalization curriculum-level-change" onSubmit={resolveCurriculumLevel}>
      <label htmlFor="curriculum-level">Learning level</label>
      <select id="curriculum-level" value={level} onChange={(event) => setLevel(Number(event.target.value))}>
        <option value={1}>Level 1 · Beginner</option><option value={2}>Level 2 · Technical</option><option value={3}>Level 3 · Advanced</option>
      </select>
      <button className="secondary-button" type="submit" disabled={personalizing || level === lesson.level}>
        {personalizing ? "Opening level…" : "Change level"}
      </button>
    </form>}
    {error && <p className="alert" role="alert">{error}</p>}
    {!needsTheory && <>
    <LessonProgress studentId={student?.student_id} lessonId={lesson.lesson_id} />
    <section className="video-callout"><div><p className="eyebrow">Keep learning</p><h2>Practice and watch</h2><p>Check your understanding with a five-question assessment or generate a narrated video.</p></div><div className="lesson-actions"><Link className="secondary-button inline-button" to={`/app/lessons/${lesson.lesson_id}/assessment`}>Take assessment</Link><Link className="primary-button inline-button" to={`/app/lessons/${lesson.lesson_id}/video`}>Open video</Link></div></section>
    </>}
  </article>;
}
