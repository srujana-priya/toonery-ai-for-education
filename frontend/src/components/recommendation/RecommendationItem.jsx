import { Link } from "react-router-dom";

export default function RecommendationItem({ recommendation, onComplete, completing = false }) {
  const destination = recommendation.lesson_id
    ? `/app/lessons/${recommendation.lesson_id}`
    : recommendation.concept_id ? "/app/knowledge" : null;
  return <li className="recommendation-item">
    <div className="recommendation-copy"><div className="recommendation-tags"><span className="tag">{recommendation.recommendation_type.replaceAll("_", " ")}</span><span className="tag">Priority {recommendation.priority}</span><span className="tag">{recommendation.status}</span></div>
      <p>{recommendation.reason}</p>
      {recommendation.lesson_title && <p className="muted">Lesson: {recommendation.lesson_title}</p>}
      {recommendation.concept_name && <p className="muted">Concept: {recommendation.concept_name}</p>}
      {destination && <Link className="recommendation-link" to={destination}>{recommendation.lesson_title ? "Open recommended lesson" : "Review concept evidence"}</Link>}
    </div>
    {recommendation.status === "PENDING" && onComplete && <button type="button" className="secondary-button" disabled={completing} onClick={() => onComplete(recommendation.recommendation_id)}>{completing ? "Saving…" : "Mark action done"}</button>}
  </li>;
}
