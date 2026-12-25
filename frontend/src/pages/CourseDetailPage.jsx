import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { courseApi } from "../api/courseApi.js";

export default function CourseDetailPage() {
  const { courseId } = useParams(); const [data, setData] = useState(null); const [error, setError] = useState("");
  useEffect(() => { let alive = true; courseApi.getCourse(courseId).then((v) => alive && setData(v)).catch((e) => alive && setError(e.message)); return () => { alive = false; }; }, [courseId]);
  if (error) return <p className="alert" role="alert">{error}</p>; if (!data) return <p role="status">Loading course…</p>;
  const { course, learning_paths: paths } = data;
  return <section><Link to="/app/courses">← Courses</Link><p className="eyebrow">Course</p><h1>{course.title}</h1><p>{course.description}</p><h2>Learning paths</h2>
    {paths.length ? <div className="card-grid">{paths.map((path) => <Link className="content-card" key={path.learning_path_id} to={`/app/learning-paths/${path.learning_path_id}`}><h3>{path.title}</h3><p>{path.description}</p><span>{path.path_type}</span></Link>)}</div> : <p className="empty-state">No learning paths are available.</p>}
  </section>;
}
