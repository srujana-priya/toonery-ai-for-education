import { useCallback, useEffect, useState } from "react";
import { knowledgeApi } from "../api/knowledgeApi.js";

export function useKnowledge(studentId) {
  const [graph, setGraph] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(Boolean(studentId));

  const refresh = useCallback(async () => {
    if (!studentId) {
      setGraph(null);
      setLoading(false);
      return;
    }
    setLoading(true);
    setError("");
    try {
      setGraph(await knowledgeApi.getStudentKnowledgeGraph(studentId));
    } catch (cause) {
      setError(cause.message || "Knowledge data could not be loaded.");
    } finally {
      setLoading(false);
    }
  }, [studentId]);

  useEffect(() => { refresh(); }, [refresh]);
  return { graph, error, loading, refresh };
}
