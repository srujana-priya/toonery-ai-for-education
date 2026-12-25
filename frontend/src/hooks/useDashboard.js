import { useCallback, useEffect, useState } from "react";
import { dashboardApi } from "../api/dashboardApi.js";
import { lessonApi } from "../api/lessonApi.js";

export function useDashboard(studentId) {
  const [dashboard, setDashboard] = useState(null);
  const [savedLessons, setSavedLessons] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [reloadKey, setReloadKey] = useState(0);

  const retry = useCallback(() => setReloadKey((value) => value + 1), []);
  useEffect(() => {
    if (!studentId) { setLoading(false); return undefined; }
    let active = true;
    setLoading(true);
    setError("");
    Promise.allSettled([
      dashboardApi.getDashboard(studentId),
      lessonApi.getStudentLessons(studentId),
    ]).then(([dashboardResult, lessonResult]) => {
      if (!active) return;
      if (dashboardResult.status === "rejected") {
        setError(dashboardResult.reason?.message || "Dashboard data could not be loaded.");
        return;
      }
      setDashboard(dashboardResult.value);
      setSavedLessons(lessonResult.status === "fulfilled" ? lessonResult.value : []);
    }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [studentId, reloadKey]);

  return { dashboard, savedLessons, loading, error, retry, setDashboard };
}
