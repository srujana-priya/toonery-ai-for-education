import { createContext, useCallback, useEffect, useMemo, useState } from "react";
import { authApi } from "../api/authApi.js";

export const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [student, setStudent] = useState(null);
  const [isLoading, setIsLoading] = useState(true);
  const refresh = useCallback(async () => {
    try {
      const current = await authApi.getCurrentStudent();
      setStudent(current);
      return current;
    } catch {
      setStudent(null);
      return null;
    } finally {
      setIsLoading(false);
    }
  }, []);
  useEffect(() => { refresh(); }, [refresh]);
  const value = useMemo(() => ({
    student,
    isLoading,
    isAuthenticated: Boolean(student),
    refresh,
    setStudent,
    async logout() {
      try { await authApi.logout(); } finally { setStudent(null); }
    },
  }), [student, isLoading, refresh]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
