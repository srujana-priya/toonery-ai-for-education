import { useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { authApi } from "../api/authApi.js";
import { useAuth } from "../hooks/useAuth.js";
import AuthLayout from "../layouts/AuthLayout.jsx";

export default function LoginPage() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const { refresh } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  async function submit(event) {
    event.preventDefault(); setError(""); setSubmitting(true);
    try {
      await authApi.login({ email, password });
      await refresh();
      navigate(location.state?.from?.pathname || "/app/dashboard", { replace: true });
    } catch (cause) { setError(cause.message); }
    finally { setSubmitting(false); }
  }
  return <AuthLayout title="Welcome back">
    <form className="stack-form" onSubmit={submit}>
      <label>Email<input type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} /></label>
      <label>Password<input type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} /></label>
      {error && <p className="alert" role="alert">{error}</p>}
      <button className="primary-button" disabled={submitting}>{submitting ? "Signing in…" : "Sign in"}</button>
    </form>
    <p className="auth-foot">New to WH? <Link to="/register">Create an account</Link></p>
  </AuthLayout>;
}
