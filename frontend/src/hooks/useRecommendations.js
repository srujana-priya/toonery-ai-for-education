import { useCallback, useEffect, useState } from "react";
import { recommendationApi } from "../api/recommendationApi.js";

export function useRecommendations(studentId) {
  const [recommendations, setRecommendations] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [reloadKey, setReloadKey] = useState(0);
  const retry = useCallback(() => setReloadKey((value) => value + 1), []);

  useEffect(() => {
    if (!studentId) { setLoading(false); return undefined; }
    let active = true;
    setLoading(true);
    setError("");
    recommendationApi.getStudentRecommendations(studentId).then((data) => {
      if (active) setRecommendations(data.recommendations || []);
    }).catch((cause) => {
      if (active) setError(cause.message || "Recommendations could not be loaded.");
    }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [studentId, reloadKey]);

  return { recommendations, setRecommendations, loading, error, retry };
}
