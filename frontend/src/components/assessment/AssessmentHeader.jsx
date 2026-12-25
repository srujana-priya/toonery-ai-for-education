export default function AssessmentHeader({ assessment }) {
  return <header className="assessment-header">
    <p className="eyebrow">Lesson assessment</p>
    <h1>{assessment?.title || "Assessment"}</h1>
    <p>{assessment?.instructions || "Answer all questions. Your score is calculated after submission."}</p>
    <span className="tag">{assessment?.total_questions ?? 5} questions</span>
  </header>;
}
