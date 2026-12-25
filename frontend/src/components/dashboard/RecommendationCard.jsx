import { RecommendationList } from "../recommendation/RecommendationList.jsx";
import { Link } from "react-router-dom";

export default function RecommendationCard({ recommendations = [], onComplete, completingId = null }) {
  return <section className="dashboard-panel" aria-labelledby="recommendations-title">
    <div className="section-heading"><div><p className="eyebrow">Evidence-based next actions</p><h2 id="recommendations-title">Recommended for you</h2></div><Link to="/app/recommendations">Manage recommendations</Link></div>
    <RecommendationList recommendations={recommendations.slice(0, 3)} onComplete={onComplete} completingId={completingId} />
  </section>;
}
