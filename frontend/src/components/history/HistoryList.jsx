import HistoryItem from "./HistoryItem.jsx";

export default function HistoryList({ events }) {
  if (!events.length) return <p className="empty-state">Your learning activity will appear here.</p>;
  return <ol className="history-list">{events.map((event) => <HistoryItem key={event.history_id} event={event} />)}</ol>;
}
