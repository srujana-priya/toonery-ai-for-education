export default function AnswerInput({ question, value = "", onChange }) {
  if (question.question_type === "MCQ") {
    return <fieldset className="answer-options">
      <legend className="sr-only">Choose an answer</legend>
      {(question.options || []).map((option, index) => <label key={`${question.question_id}-${index}`}>
        <input type="radio" name={question.question_id} value={option} checked={value === option} onChange={() => onChange(option)} />
        <span>{option}</span>
      </label>)}
    </fieldset>;
  }
  return <label className="answer-text">
    <span>{question.question_type === "CODE_OUTPUT" ? "Your output" : "Your answer"}</span>
    <textarea rows={question.question_type === "CODE_OUTPUT" ? 3 : 2} value={value} onChange={(event) => onChange(event.target.value)} />
  </label>;
}
