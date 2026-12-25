import { useCallback, useEffect, useState } from "react";
import { historyApi } from "../api/historyApi.js";
import { useAuth } from "../hooks/useAuth.js";
import HistoryList from "../components/history/HistoryList.jsx";
import "../styles/history.css";

const PAGE_SIZE = 20;

export default function HistoryPage() {
  const { student } = useAuth();
  const [events, setEvents] = useState([]);
  const [pagination, setPagination] = useState(null);
  const [offset, setOffset] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const load = useCallback(async (nextOffset = 0) => {
    if (!student?.student_id) return;
    setLoading(true); setError("");
    try {
      const result = await historyApi.getHistory(student.student_id, { limit: PAGE_SIZE, offset: nextOffset });
      setEvents(result.events); setPagination(result.pagination); setOffset(nextOffset);
    } catch (cause) { setError(cause.message); }
    finally { setLoading(false); }
  }, [student?.student_id]);
  useEffect(() => { load(0); }, [load]);

  return <section className="history-page">
    <header className="history-heading"><div><p className="eyebrow">Your learning record</p><h1>Learning history</h1><p>Saved lessons, assessment activity, and recorded knowledge updates.</p></div>
      <button className="secondary-button" type="button" disabled={loading} onClick={() => load(offset)}>Refresh</button></header>
    {loading && <p role="status">Loading your learning history…</p>}
    {!loading && error && <div className="alert" role="alert"><p>{error}</p><button type="button" className="secondary-button" onClick={() => load(offset)}>Try again</button></div>}
    {!loading && !error && <><HistoryList events={events} />{pagination && pagination.total > PAGE_SIZE && <nav className="history-pagination" aria-label="History pages">
      <button className="secondary-button" type="button" disabled={loading || offset === 0} onClick={() => load(Math.max(0, offset - PAGE_SIZE))}>Newer</button>
      <span>Showing {offset + 1}–{Math.min(offset + events.length, pagination.total)} of {pagination.total}</span>
      <button className="secondary-button" type="button" disabled={loading || !pagination.has_more} onClick={() => load(offset + PAGE_SIZE)}>Older</button>
    </nav>}</>}
  </section>;
}
