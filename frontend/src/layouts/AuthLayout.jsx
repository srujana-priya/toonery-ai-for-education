import { Link } from "react-router-dom";

export default function AuthLayout({ title, children }) {
  return <main className="auth-shell">
    <section className="auth-card"><Link className="brand" to="/login">WH <span>Learn clearly</span></Link>
      <h1>{title}</h1>{children}
    </section>
  </main>;
}
