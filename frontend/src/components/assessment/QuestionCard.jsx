import AnswerInput from "./AnswerInput.jsx";

export default function QuestionCard({ question, index, value, onChange }) {
  return <article className="question-card">
    <p className="eyebrow">Question {index + 1} · {question.marks} marks</p>
    <h2>{question.question_text}</h2>
    <AnswerInput question={question} value={value} onChange={onChange} />
  </article>;
}
