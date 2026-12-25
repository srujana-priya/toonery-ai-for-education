export default function AssessmentProgress({ answered, total }) {
  const percent = total ? Math.round(answered / total * 100) : 0;
  return <section className="assessment-progress" aria-label="Assessment progress">
    <div><strong>{answered} of {total} answered</strong><span>{percent}%</span></div>
    <div className="progress-track" role="progressbar" aria-valuemin="0" aria-valuemax={total} aria-valuenow={answered}>
      <span style={{ width: `${percent}%` }} />
    </div>
  </section>;
}
