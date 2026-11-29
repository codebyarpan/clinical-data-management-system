import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, fmtDate, qs } from "../api.js";
import { Badge, ErrorBox, Loading, Pager, useLoad } from "../components/ui.jsx";

export default function Patients() {
  const nav = useNavigate();
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const limit = 25;
  const { data, error, loading } = useLoad(() => api.get("/patients" + qs({ search, limit, offset })), [search, offset]);
  return (
    <>
      <div className="filters">
        <input className="f grow" placeholder="Search by name or patient ID…" value={search}
          onChange={(e) => { setSearch(e.target.value); setOffset(0); }} />
      </div>
      <ErrorBox error={error} />
      <div className="panel flush">
        {loading && !data ? <div className="ph"><Loading /></div> : (
          <table>
            <thead><tr><th>Name</th><th>Gender</th><th>Date of birth</th><th>Complete panels</th><th>Open DQ issues</th><th>Open flags</th></tr></thead>
            <tbody>
              {data?.items.map((p) => (
                <tr key={p.id} className="click" onClick={() => nav(`/patients/${p.id}`)}>
                  <td><b>{p.first_name} {p.last_name}</b>{p.death_date && <span className="muted small"> (deceased)</span>}</td>
                  <td>{p.gender || "—"}</td><td>{fmtDate(p.birth_date)}</td><td>{p.panels}</td>
                  <td>{p.open_issues ? <Badge kind="md">{p.open_issues}</Badge> : "0"}</td>
                  <td>{p.open_flags ? <Badge kind="hi">{p.open_flags}</Badge> : "0"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {data && <Pager total={data.total} limit={limit} offset={offset} onChange={setOffset} />}
      </div>
    </>
  );
}
