import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { useAuth } from "../hooks/useAuth.js";

export default function AppLayout() {
  const { student, logout } = useAuth();
  const navigate = useNavigate();
  async function signOut() {
    await logout();
    navigate("/login", { replace: true });
  }
  return <div className="app-shell">
    <header className="topbar">
      <NavLink className="brand" to="/app/dashboard">WH <span>Learn clearly</span></NavLink>
      <nav aria-label="Primary navigation">
        <NavLink to="/app/dashboard">Home</NavLink>
        <NavLink to="/app/courses">Courses</NavLink>
        <NavLink to="/app/lessons/new">Create lesson</NavLink>
        <NavLink to="/app/assessments/history">Assessments</NavLink>
        <NavLink to="/app/history">History</NavLink>
        <NavLink to="/app/progress">Progress</NavLink>
        <NavLink to="/app/knowledge">Knowledge</NavLink>
        <NavLink to="/app/recommendations">Recommendations</NavLink>
      </nav>
      <div className="account"><span>{student?.name}</span><button className="quiet-button" onClick={signOut}>Log out</button></div>
    </header>
    <main className="page-shell"><Outlet /></main>
  </div>;
}
