import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { authApi } from "../api/authApi.js";
import AuthLayout from "../layouts/AuthLayout.jsx";

export default function RegisterPage() {
  const [form, setForm] = useState({ name: "", email: "", password: "" });
  const [error, setError] = useState(""); const [submitting, setSubmitting] = useState(false);
  const navigate = useNavigate();
  async function submit(event) {
    event.preventDefault(); setError(""); setSubmitting(true);
    try { await authApi.register(form); navigate("/login", { replace: true }); }
    catch (cause) { setError(cause.message); }
    finally { setSubmitting(false); }
  }
  return <AuthLayout title="Create your account">
    <form className="stack-form" onSubmit={submit}>
      <label>Name<input autoComplete="name" required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></label>
      <label>Email<input type="email" autoComplete="email" required value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></label>
      <label>Password<input type="password" autoComplete="new-password" required value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} /></label>
      {error && <p className="alert" role="alert">{error}</p>}
      <button className="primary-button" disabled={submitting}>{submitting ? "Creating account…" : "Create account"}</button>
    </form>
    <p className="auth-foot">Already registered? <Link to="/login">Sign in</Link></p>
  </AuthLayout>;
}
