import { useState } from "react";
import { Link } from "react-router-dom";
import { api, qs } from "../api.js";
import { Badge, ErrorBox, Loading, Pager, REVIEW_LABEL, SEV_LABEL, useLoad } from "../components/ui.jsx";

export default function DataQuality() {
  const [f, setF] = useState({ category: "", severity: "", status: "open", search: "" });
  const [offset, setOffset] = useState(0);
  const [report, setReport] = useState(null);
  const [busy, setBusy] = useState(false);
  const limit = 25;
  const { data, error, loading, reload } = useLoad(
    () => api.get("/quality/issues" + qs({ ...f, limit, offset })), [f.category, f.severity, f.status, f.search, offset]);
  const set = (k) => (e) => { setF({ ...f, [k]: e.target.value }); setOffset(0); };

  async function act(issue, status) {
    await api.patch(`/quality/issues/${issue.id}`, { status });
    reload();
  }
  async function makeReport() {
    setBusy(true);
    try { setReport(await api.post("/reports/quality", {})); } finally { setBusy(false); }
  }

  return (
    <>
      <div className="filters">
        <select className="f" value={f.category} onChange={set("category")}>
          <option value="">Category: All</option>{["conformance", "completeness", "plausibility", "duplicate"].map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
        <select className="f" value={f.severity} onChange={set("severity")}>
          <option value="">Severity: All</option>{["high", "medium", "low"].map((c) => <option key={c} value={c}>{SEV_LABEL[c]}</option>)}
        </select>
        <select className="f" value={f.status} onChange={set("status")}>
          {["open", "resolved", "dismissed", "all"].map((c) => <option key={c} value={c}>Status: {c}</option>)}
        </select>
        <input className="f grow" placeholder="Search patient, rule or detail…" value={f.search} onChange={set("search")} />
        <button className="btn p" onClick={makeReport} disabled={busy}>{busy ? "Generating…" : "Generate DQ report"}</button>
      </div>
      {report && (
        <div className="panel">
          <h3>Data-quality report ({report.statistics.open_total} open issues)</h3>
          {report.narrative && <p className="mb" style={{ lineHeight: 1.55 }}>{report.narrative}</p>}
          <table><thead><tr><th>Rule</th><th>Severity</th><th>Open</th><th>Example</th></tr></thead>
            <tbody>{report.statistics.top_open_rules.map((r) => (
              <tr key={r.rule}><td><b>{r.rule}</b></td><td><Badge kind={r.severity}>{SEV_LABEL[r.severity]}</Badge></td><td>{r.open}</td><td className="small">{r.example}</td></tr>))}
            </tbody></table>
          <div className="muted small mt">Counts computed directly from the database; the summary text is generated locally by Gemma 3 4B.</div>
        </div>
      )}
      <ErrorBox error={error} />
      <div className="panel flush">
        {loading && !data ? <div className="ph"><Loading /></div> : (
          <table>
            <thead><tr><th>Rule ID</th><th>Category</th><th>Severity</th><th>Patient</th><th>Record</th><th>Detail</th><th>Status</th><th>Action</th></tr></thead>
            <tbody>
              {data?.items.length === 0 && <tr><td colSpan={8} className="muted">No issues match these filters</td></tr>}
              {data?.items.map((i) => (
                <tr key={i.id}>
                  <td><b>{i.rule_id}</b></td><td>{i.category}</td><td><Badge kind={i.severity}>{SEV_LABEL[i.severity]}</Badge></td>
                  <td>{i.patient_id ? <Link to={`/patients/${i.patient_id}`}>{i.patient_name || i.patient_id.slice(0, 8)}</Link> : "—"}</td>
                  <td className="small">{i.table_name} {String(i.record_id).length > 24 ? String(i.record_id).slice(0, 22) + "…" : i.record_id}</td>
                  <td>{i.detail}</td>
                  <td><Badge kind={i.status}>{REVIEW_LABEL[i.status] || i.status}</Badge></td>
                  <td className="row" style={{ flexWrap: "nowrap" }}>
                    {i.status === "open" ? <>
                      <button className="btn p" onClick={() => act(i, "resolved")}>Accept</button>
                      <button className="btn" onClick={() => act(i, "dismissed")}>Dismiss</button></>
                      : <button className="btn" onClick={() => act(i, "open")}>Reopen</button>}
                  </td>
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
