import { Link } from "react-router-dom";

export default function KnowledgeSummary({ summary }) {
  if (!summary) return null;
  return <section className="dashboard-panel" aria-labelledby="knowledge-summary-title">
    <div className="section-heading"><div><p className="eyebrow">Persisted assessment evidence</p><h2 id="knowledge-summary-title">Knowledge overview</h2></div><Link to="/app/knowledge">Open knowledge graph</Link></div>
    <div className="knowledge-count-grid">{["STRONG", "MASTERED", "DEVELOPING", "WEAK", "UNKNOWN"].map((status) => <div key={status}><strong>{summary[status] || 0}</strong><span>{status.toLowerCase()}</span></div>)}</div>
    <p className="muted">Watching a video does not change mastery.</p>
  </section>;
}
