export default function QuestionResult({ answer, index }) {
  return <article className={`question-result ${answer.is_correct ? "correct" : "incorrect"}`}>
    <p className="eyebrow">Question {index + 1} · {answer.score}/{answer.marks} marks</p>
    <h2>{answer.question_text}</h2>
    <p><strong>Your answer:</strong> {answer.student_answer}</p>
    {!answer.is_correct && <p><strong>Expected answer:</strong> {answer.correct_answer}</p>}
    <p>{answer.explanation}</p>
    <p className="result-feedback">{answer.feedback}</p>
  </article>;
}
