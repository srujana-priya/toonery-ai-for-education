import RecommendationItem from "./RecommendationItem.jsx";

export function RecommendationList({ recommendations = [], onComplete, completingId = null }) {
  if (!recommendations.length) return <p className="empty-state">No learning action is recommended yet. Recommendations appear when persisted assessment or curriculum evidence supports one.</p>;
  return <ul className="recommendation-list">{recommendations.map((recommendation) => <RecommendationItem
    key={recommendation.recommendation_id}
    recommendation={recommendation}
    onComplete={onComplete}
    completing={completingId === recommendation.recommendation_id}
  />)}</ul>;
}
