const LABELS = {
  LESSON_CREATED: "Lesson saved",
  ASSESSMENT_CREATED: "Assessment prepared",
  ASSESSMENT_STARTED: "Assessment started",
  ASSESSMENT_ATTEMPT_COMPLETED: "Assessment completed",
  KNOWLEDGE_UPDATED: "Knowledge updated",
  VIDEO_STARTED: "Video started",
  VIDEO_COMPLETED: "Video completed",
  RECOMMENDATION_CREATED: "Recommendation added",
  RECOMMENDATION_COMPLETED: "Recommendation completed",
  LESSON_COMPLETED: "Lesson completed",
};

export default function HistoryItem({ event }) {
  const details = event.details || {};
  const date = new Date(event.created_at);
  return <li className="history-event">
    <div className="history-event-copy">
      <strong>{LABELS[event.activity_type] || event.activity_type.replaceAll("_", " ").toLowerCase()}</strong>
      <small>{Number.isNaN(date.valueOf()) ? event.created_at : date.toLocaleString()}</small>
      {event.entity_type === "LESSON" && <Link to={`/app/lessons/${encodeURIComponent(event.entity_id)}`}>Open lesson</Link>}
      {event.entity_type === "ASSESSMENT_ATTEMPT" && <><small>Attempt {details.attempt_number ?? "—"}</small><Link to={`/app/attempts/${encodeURIComponent(event.entity_id)}`}>Review attempt</Link></>}
    </div>
    {event.activity_type === "ASSESSMENT_ATTEMPT_COMPLETED" && <span className="history-outcome">
      {typeof details.score === "number" ? `${details.score} points` : "Completed"}
      {typeof details.percentage === "number" ? ` · ${Number(details.percentage).toFixed(1)}%` : ""}
    </span>}
  </li>;
}
import { Link } from "react-router-dom";
