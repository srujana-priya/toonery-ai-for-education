import { useState } from "react";
import { Link } from "react-router-dom";
import { recommendationApi } from "../api/recommendationApi.js";
import { useAuth } from "../hooks/useAuth.js";
import { useDashboard } from "../hooks/useDashboard.js";
import CurrentLearning from "../components/dashboard/CurrentLearning.jsx";
import KnowledgeSummary from "../components/dashboard/KnowledgeSummary.jsx";
import ProgressSummary from "../components/dashboard/ProgressSummary.jsx";
import RecentActivity from "../components/dashboard/RecentActivity.jsx";
import RecommendationCard from "../components/dashboard/RecommendationCard.jsx";
import "../styles/dashboard.css";
import "../styles/progress.css";

export default function DashboardPage() {
  const { student } = useAuth();
  const { dashboard, savedLessons, loading, error, retry, setDashboard } = useDashboard(student?.student_id);
  const [completingId, setCompletingId] = useState(null);
  const [actionError, setActionError] = useState("");

  async function completeRecommendation(recommendationId) {
    setCompletingId(recommendationId);
    setActionError("");
    try {
      const result = await recommendationApi.completeRecommendation(recommendationId);
      setDashboard((current) => current && ({
        ...current,
        recommendations: current.recommendations.map((item) => item.recommendation_id === recommendationId
          ? { ...item, status: result.status, completed_at: new Date().toISOString() }
          : item),
      }));
    } catch (cause) {
      setActionError(cause.message || "The recommendation could not be updated.");
    } finally {
      setCompletingId(null);
    }
  }

  if (loading) return <section className="dashboard-page"><p role="status">Loading your dashboard…</p></section>;
  if (error) return <section className="dashboard-page"><div className="alert" role="alert"><p>{error}</p><button type="button" className="secondary-button" onClick={retry}>Try again</button></div></section>;
  if (!dashboard) return <section className="dashboard-page"><p className="empty-state">Dashboard data is not available.</p></section>;

  return <div className="dashboard-page">
    <header className="dashboard-hero">
      <div><p className="eyebrow">Your learning space</p><h1>Welcome, {student?.name || "learner"}</h1>
        <p>Continue from your persisted learning record and explore the curriculum available to you.</p></div>
      <div className="dashboard-hero-actions"><Link className="primary-button inline-button" to="/app/lessons/new">Create a lesson</Link><Link className="secondary-button inline-button" to="/app/courses">Browse courses</Link></div>
    </header>

    <section className="dashboard-panel" aria-labelledby="progress-summary-title">
      <div className="section-heading"><div><p className="eyebrow">From saved assessment and video records</p><h2 id="progress-summary-title">Your progress</h2></div><Link to="/app/progress">Details</Link></div>
      <ProgressSummary progress={dashboard.progress} />
    </section>

    <CurrentLearning courses={dashboard.courses} learningPaths={dashboard.learning_paths} currentLearning={dashboard.current_learning} />
    <RecommendationCard recommendations={dashboard.recommendations} onComplete={completeRecommendation} completingId={completingId} />
    {actionError && <p className="alert" role="alert">{actionError}</p>}
    <div className="dashboard-two-column"><RecentActivity events={dashboard.recent_activity} /><KnowledgeSummary summary={dashboard.knowledge_summary} /></div>

    <section className="dashboard-panel saved-lessons" aria-labelledby="saved-lessons-title">
      <div className="section-heading"><div><p className="eyebrow">Your library</p><h2 id="saved-lessons-title">Saved lessons</h2></div></div>
      {!savedLessons.length && <p className="empty-state">Your generated lessons will appear here.</p>}
      {!!savedLessons.length && <div className="card-grid">{savedLessons.map((lesson) => <Link className="content-card" key={lesson.lesson_id} to={`/app/lessons/${lesson.lesson_id}`}><h3>{lesson.title}</h3><p>{lesson.topic}</p><span>Level {lesson.level}</span></Link>)}</div>}
    </section>
  </div>;
}
