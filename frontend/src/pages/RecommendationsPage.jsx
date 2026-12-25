import { useState } from "react";
import { Link } from "react-router-dom";
import { recommendationApi } from "../api/recommendationApi.js";
import { useAuth } from "../hooks/useAuth.js";
import { useRecommendations } from "../hooks/useRecommendations.js";
import { RecommendationList } from "../components/recommendation/RecommendationList.jsx";
import "../styles/recommendation.css";

export default function RecommendationsPage() {
  const { student } = useAuth();
  const { recommendations, setRecommendations, loading, error, retry } = useRecommendations(student?.student_id);
  const [completingId, setCompletingId] = useState(null);
  const [actionError, setActionError] = useState("");

  async function completeRecommendation(recommendationId) {
    setCompletingId(recommendationId);
    setActionError("");
    try {
      const result = await recommendationApi.completeRecommendation(recommendationId);
      setRecommendations((current) => current.map((item) => item.recommendation_id === recommendationId
        ? { ...item, status: result.status, completed_at: new Date().toISOString() }
        : item));
    } catch (cause) {
      setActionError(cause.message || "The recommendation could not be updated.");
    } finally {
      setCompletingId(null);
    }
  }

  return <section className="recommendations-page">
    <header className="recommendations-heading"><div><p className="eyebrow">Evidence-based next actions</p><h1>Recommendations</h1><p>Suggestions are based on your saved assessment evidence, concept relationships, and learning paths available to you.</p></div>
      <Link className="secondary-button" to="/app/dashboard">Back to dashboard</Link></header>
    {loading && <p role="status">Loading recommendations…</p>}
    {!loading && error && <div className="alert" role="alert"><p>{error}</p><button type="button" className="secondary-button" onClick={retry}>Try again</button></div>}
    {!loading && !error && <>
      {actionError && <p className="alert" role="alert">{actionError}</p>}
      <div className="recommendations-toolbar"><p>{recommendations.filter((item) => item.status === "PENDING").length} pending action{recommendations.filter((item) => item.status === "PENDING").length === 1 ? "" : "s"}</p><button className="secondary-button" type="button" disabled={loading} onClick={retry}>Refresh</button></div>
      <RecommendationList recommendations={recommendations} onComplete={completeRecommendation} completingId={completingId} />
    </>}
  </section>;
}
