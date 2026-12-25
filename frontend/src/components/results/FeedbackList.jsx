import QuestionResult from "./QuestionResult.jsx";

export default function FeedbackList({ answers }) {
  if (!answers?.length) return <p className="empty-state">No submitted answers are available.</p>;
  return <section className="result-list" aria-label="Question feedback">
    {answers.map((answer, index) => <QuestionResult key={answer.answer_id || answer.question_id} answer={answer} index={index} />)}
  </section>;
}
