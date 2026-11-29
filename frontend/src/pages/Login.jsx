import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api.js";
import { useAuth } from "../App.jsx";

export default function Login() {
  const { login } = useAuth();
  const nav = useNavigate();
  const [username, setU] = useState("");
  const [password, setP] = useState("");
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);

  async function submit(e) {
    e.preventDefault();
    setBusy(true); setError(null);
    try {
      const s = await api.post("/auth/login", { username, password });
      login(s);
      nav("/", { replace: true });
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="login">
      <form className="box" onSubmit={submit}>
        <h2>ClinData AI</h2>
        <div className="muted small">AI-Powered Clinical Data Management System</div>
        <label>Username</label>
        <input className="f" value={username} onChange={(e) => setU(e.target.value)} autoFocus />
        <label>Password</label>
        <input className="f" type="password" value={password} onChange={(e) => setP(e.target.value)} />
        {error && <div className="err mt small">{error}</div>}
        <button className="btn p mt" style={{ width: "100%", justifyContent: "center", padding: "10px" }} disabled={busy}>
          {busy ? "Signing in…" : "Sign in"}
        </button>
        <div className="muted small mt">Demo users: admin, datamanager, clinician, researcher</div>
      </form>
    </div>
  );
}
