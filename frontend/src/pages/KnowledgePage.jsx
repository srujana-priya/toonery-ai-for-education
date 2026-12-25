import { useAuth } from "../hooks/useAuth.js";
import { useKnowledge } from "../hooks/useKnowledge.js";
import KnowledgeList from "../components/knowledge/KnowledgeList.jsx";
import "../styles/knowledge.css";

export default function KnowledgePage() {
  const { student } = useAuth();
  const { graph, error, loading, refresh } = useKnowledge(student?.student_id);
  return <section className="knowledge-page">
    <header className="knowledge-page-heading">
      <div><p className="eyebrow">Your learning evidence</p><h1>Knowledge graph</h1><p>Concepts are linked to lessons. Mastery changes only after completed assessment answers.</p></div>
      <button type="button" className="secondary-button" onClick={refresh} disabled={loading}>Refresh</button>
    </header>
    {loading && <p role="status">Loading your knowledge graph…</p>}
    {!loading && error && <div className="alert" role="alert"><p>{error}</p><button type="button" onClick={refresh}>Try again</button></div>}
    {!loading && !error && graph && <KnowledgeList graph={graph} />}
  </section>;
}
