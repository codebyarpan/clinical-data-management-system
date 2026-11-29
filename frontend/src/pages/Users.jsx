import { useState } from "react";
import { api, fmtDate } from "../api.js";
import { Badge, ErrorBox, useLoad } from "../components/ui.jsx";

const ROLES = ["admin", "data_manager", "clinician", "researcher"];

export default function Users() {
  const users = useLoad(() => api.get("/users"), []);
  const audit = useLoad(() => api.get("/users/audit?limit=100"), []);
  const [form, setForm] = useState({ username: "", password: "", role: "clinician" });
  const [error, setError] = useState(null);

  async function create(e) {
    e.preventDefault(); setError(null);
    try { await api.post("/users", form); setForm({ username: "", password: "", role: "clinician" }); users.reload(); audit.reload(); }
    catch (err) { setError(err); }
  }
  async function update(u, body) { await api.patch(`/users/${u.id}`, body); users.reload(); audit.reload(); }

  return (
    <div className="grid2">
      <div>
        <div className="panel">
          <h3>Add user</h3>
          <form className="row" onSubmit={create}>
            <input className="f" placeholder="Username" value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} />
            <input className="f" type="password" placeholder="Password (8+ chars)" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} />
            <select className="f" value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>{ROLES.map((r) => <option key={r}>{r}</option>)}</select>
            <button className="btn p">Create</button>
          </form>
        </div>
        <ErrorBox error={error || users.error} />
        <div className="panel flush">
          <table><thead><tr><th>User</th><th>Role</th><th>Status</th><th>Created</th></tr></thead>
            <tbody>{users.data?.map((u) => (
              <tr key={u.id}><td><b>{u.username}</b></td>
                <td><select className="f" value={u.role} onChange={(e) => update(u, { role: e.target.value })}>{ROLES.map((r) => <option key={r}>{r}</option>)}</select></td>
                <td><button className="btn" onClick={() => update(u, { is_active: !u.is_active })}>{u.is_active ? <Badge kind="ok">Active</Badge> : <Badge>Disabled</Badge>}</button></td>
                <td>{fmtDate(u.created_at)}</td></tr>))}
            </tbody></table>
        </div>
      </div>
      <div className="panel flush">
        <div className="ph">Audit log (append-only)</div>
        <table><thead><tr><th>Time</th><th>User</th><th>Action</th><th>Detail</th></tr></thead>
          <tbody>{audit.data?.map((a) => (
            <tr key={a.id}><td className="small">{String(a.created_at).slice(0, 19).replace("T", " ")}</td><td>{a.username || "—"}</td>
              <td><b>{a.action}</b></td><td className="small muted" style={{ maxWidth: 360, wordBreak: "break-word" }}>{JSON.stringify(a.detail)}</td></tr>))}
          </tbody></table>
      </div>
    </div>
  );
}
