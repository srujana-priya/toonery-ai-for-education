import KnowledgeCard from "./KnowledgeCard.jsx";

export default function KnowledgeList({ graph }) {
  const concepts = graph.nodes.filter((node) => node.node_type === "CONCEPT");
  const lessonsByConcept = new Map(concepts.map((item) => [item.node_id, []]));
  const prereqsByConcept = new Map(concepts.map((item) => [item.node_id, []]));
  const nodeById = new Map(graph.nodes.map((node) => [node.node_id, node]));
  for (const edge of graph.edges) {
    if (edge.relationship_type === "TEACHES" && lessonsByConcept.has(edge.target)) {
      const lesson = nodeById.get(edge.source);
      if (lesson) lessonsByConcept.get(edge.target).push(lesson);
    }
    if (edge.relationship_type === "PREREQUISITE_OF" && prereqsByConcept.has(edge.target)) {
      const prerequisite = nodeById.get(edge.source);
      if (prerequisite) prereqsByConcept.get(edge.target).push(prerequisite.label);
    }
    if (edge.relationship_type === "REQUIRES" && prereqsByConcept.has(edge.source)) {
      const prerequisite = nodeById.get(edge.target);
      if (prerequisite) prereqsByConcept.get(edge.source).push(prerequisite.label);
    }
  }
  if (!concepts.length) return <p className="empty-state">No concept links are available yet. Open a lesson and complete its assessment to build your learning graph.</p>;
  return <div className="knowledge-list">{concepts.map((concept) => <KnowledgeCard
    key={concept.node_id}
    concept={concept}
    lessons={lessonsByConcept.get(concept.node_id)}
    prerequisites={prereqsByConcept.get(concept.node_id)}
  />)}</div>;
}
