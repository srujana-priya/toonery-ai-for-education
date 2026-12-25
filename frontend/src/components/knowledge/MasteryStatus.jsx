const labels = {
  NO_EVIDENCE: "No assessment evidence yet",
  UNKNOWN: "Very limited or low mastery evidence",
  WEAK: "Needs review",
  DEVELOPING: "Developing",
  STRONG: "Strong",
  MASTERED: "Mastered",
};

export default function MasteryStatus({ concept }) {
  return <div className="mastery-status" aria-label={`Mastery: ${labels[concept.status] || concept.status}`}>
    <span className={`mastery-pill mastery-${concept.status.toLowerCase()}`}>{labels[concept.status] || concept.status}</span>
    {concept.has_evidence ? <dl className="mastery-metrics">
      <div><dt>Mastery</dt><dd>{Math.round(concept.mastery_score * 100)}%</dd></div>
      <div><dt>Confidence</dt><dd>{Math.round(concept.confidence_score * 100)}%</dd></div>
      <div><dt>Questions assessed</dt><dd>{concept.attempt_count}</dd></div>
    </dl> : <p className="muted-copy">A concept appears here before assessment evidence exists. No score is assumed.</p>}
  </div>;
}
