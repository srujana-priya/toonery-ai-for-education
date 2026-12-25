import { Link } from "react-router-dom";

function outcomeText(event) {
  const details = event.details || {};
  if (Number.isFinite(details.percentage)) return `${details.percentage.toFixed(1)}% · score ${details.score ?? "—"}`;
  if (details.recommendation_type) return details.recommendation_type.replaceAll("_", " ");
  return "";
}

export default function RecentActivity({ events = [] }) {
  return <section className="dashboard-panel" aria-labelledby="recent-activity-title">
    <div className="section-heading"><div><p className="eyebrow">Your record</p><h2 id="recent-activity-title">Recent activity</h2></div><Link to="/app/history">View all history</Link></div>
    {!events.length && <p className="empty-state">Learning activity will appear here as you work through lessons and assessments.</p>}
    {!!events.length && <ul className="dashboard-activity-list">{events.map((event) => <li key={event.history_id}>
      <div><strong>{event.activity_type.replaceAll("_", " ").toLowerCase()}</strong><span>{outcomeText(event)}</span></div>
      <time dateTime={event.created_at}>{new Date(event.created_at).toLocaleString()}</time>
      {event.entity_type === "LESSON" && <Link to={`/app/lessons/${event.entity_id}`}>Open lesson</Link>}
      {event.entity_type === "ATTEMPT" && <Link to={`/app/attempts/${event.entity_id}`}>View result</Link>}
    </li>)}</ul>}
  </section>;
}
