export default function ScoreSummary({ attempt }) {
  return <section className="score-summary" aria-label="Assessment score">
    <p className="eyebrow">Assessment result</p>
    <h1>{attempt.score} points</h1>
    <p>{Number(attempt.percentage).toFixed(1)}% · Attempt {attempt.attempt_number}</p>
  </section>;
}
