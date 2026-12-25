import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { courseApi } from "../api/courseApi.js";

export default function CoursesPage() {
  const [courses, setCourses] = useState([]); const [error, setError] = useState(""); const [loading, setLoading] = useState(true);
  useEffect(() => { let alive = true; courseApi.getCourses().then((items) => alive && setCourses(items)).catch((e) => alive && setError(e.message)).finally(() => alive && setLoading(false)); return () => { alive = false; }; }, []);
  if (loading) return <p role="status">Loading courses…</p>;
  if (error) return <p className="alert" role="alert">{error}</p>;
  if (!courses.length) return <p className="empty-state">No courses are available yet.</p>;
  return <section><p className="eyebrow">Explore</p><h1>Courses</h1><div className="card-grid">{courses.map((course) => <Link className="content-card" key={course.course_id} to={`/app/courses/${course.course_id}`}><h2>{course.title}</h2><p>{course.description}</p><span>{course.difficulty}</span></Link>)}</div></section>;
}
