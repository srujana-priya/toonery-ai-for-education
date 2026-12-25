import { Link } from "react-router-dom";
import MasteryStatus from "./MasteryStatus.jsx";

export default function KnowledgeCard({ concept, lessons, prerequisites }) {
  return <article className="knowledge-card">
    <div className="knowledge-card-heading">
      <div><p className="eyebrow">{concept.difficulty}</p><h2>{concept.label}</h2></div>
      <MasteryStatus concept={concept} />
    </div>
    <p>{concept.description}</p>
    {lessons.length > 0 && <div><h3>Related lessons</h3><ul>
      {lessons.map((lesson) => <li key={lesson.node_id}><Link to={`/app/lessons/${encodeURIComponent(lesson.node_id)}`}>{lesson.label}</Link>{lesson.owner === "GLOBAL" && lesson.level == null ? <span className="muted-copy"> · choose a level when starting an assessment</span> : null}</li>)}
    </ul></div>}
    {prerequisites.length > 0 && <p className="muted-copy">Prerequisites: {prerequisites.join(", ")}</p>}
  </article>;
}
