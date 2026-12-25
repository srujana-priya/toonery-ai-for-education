import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { learningPathApi } from "../api/learningPathApi.js";

export default function LearningPathPage() {
  const { learningPathId } = useParams(); const [data, setData] = useState(null); const [error, setError] = useState("");
  useEffect(() => { let alive = true; learningPathApi.getLearningPath(learningPathId).then((v) => alive && setData(v)).catch((e) => alive && setError(e.message)); return () => { alive = false; }; }, [learningPathId]);
  if (error) return <p className="alert" role="alert">{error}</p>; if (!data) return <p role="status">Loading learning path…</p>;
  const path = data.learning_path;
  return <section><Link to={`/app/courses/${path.course_id}`}>← Course</Link><p className="eyebrow">{path.path_type}</p><h1>{path.title}</h1><p>{path.description}</p>
    {!data.items.length ? <p className="empty-state">This learning path has no lessons.</p> : <ol className="lesson-list">{data.items.map(({ lesson, sequence_number: number }) => <li key={lesson.lesson_id}><span className="sequence">{String(number).padStart(2, "0")}</span><Link to={`/app/lessons/${lesson.lesson_id}`}><strong>{lesson.title}</strong><small>{lesson.topic}</small></Link><span className="tag">{lesson.student_id ? "Saved lesson" : "Curriculum"}</span></li>)}</ol>}
  </section>;
}
