import { useState } from "react";
import { api } from "../api.js";
import { useAuth } from "../App.jsx";
import { Badge, ErrorBox, PatientPicker, SEV_LABEL } from "../components/ui.jsx";

export default function Reports() {
  const { session } = useAuth();
  const [patient, setPatient] = useState("");
  const [lastN, setLastN] = useState(3);
  const [summary, setSummary] = useState(null);
  const [dq, setDq] = useState(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState(null);

  const run = (kind, fn) => async () => {
    setBusy(kind); setError(null);
    try { await fn(); } catch (e) { setError(e); } finally { setBusy(""); }
  };
  const doSummary = run("summary", async () => setSummary(await api.post("/reports/summary", { patient_id: patient, last_n: Number(lastN) })));
  const doDq = run("dq", async () => setDq(await api.post("/reports/quality", { patient_id: patient || null })));

  return (
    <>
      <div className="panel">
        <h3>Generate a report</h3>
        <div className="row">
          <PatientPicker value={patient} onChange={setPatient} />
          <select className="f" value={lastN} onChange={(e) => setLastN(e.target.value)}>
            {[1, 3, 5].map((n) => <option key={n} value={n}>Last {n} note{n > 1 ? "s" : ""}</option>)}
          </select>
          <button className="btn p" disabled={!patient || busy} onClick={doSummary}>{busy === "summary" ? "Summarising…" : "Summarise notes"}</button>
          {["admin", "data_manager"].includes(session.role) && (
            <button className="btn" disabled={!!busy} onClick={doDq}>{busy === "dq" ? "Generating…" : patient ? "DQ report for patient" : "DQ report for dataset"}</button>
          )}
        </div>
      </div>
      <ErrorBox error={error} />
      {summary && (
        <div className="panel">
          <h3>Note summary</h3>
          <p style={{ lineHeight: 1.6, whiteSpace: "pre-wrap" }}>{summary.summary}</p>
          <div className="mt small muted">Sources: {summary.sources.map((s) => `${s.label} (${s.note_type}, ${s.date})`).join("; ")}</div>
          <div className="small muted">Generated locally by Gemma 3 4B — check against the source notes.</div>
        </div>
      )}
      {dq && (
        <div className="panel">
          <h3>Data-quality report — {dq.statistics.scope} ({dq.statistics.open_total} open issues)</h3>
          {dq.narrative && <p className="mb" style={{ lineHeight: 1.55 }}>{dq.narrative}</p>}
          <table><thead><tr><th>Category</th><th>Open</th><th>Resolved</th><th>Dismissed</th></tr></thead>
            <tbody>{Object.entries(dq.statistics.by_category).map(([c, v]) => (
              <tr key={c}><td>{c}</td><td>{v.open || 0}</td><td>{v.resolved || 0}</td><td>{v.dismissed || 0}</td></tr>))}
            </tbody></table>
          <table className="mt"><thead><tr><th>Rule</th><th>Severity</th><th>Open</th><th>Example</th></tr></thead>
            <tbody>{dq.statistics.top_open_rules.map((r) => (
              <tr key={r.rule}><td><b>{r.rule}</b></td><td><Badge kind={r.severity}>{SEV_LABEL[r.severity]}</Badge></td><td>{r.open}</td><td className="small">{r.example}</td></tr>))}
            </tbody></table>
        </div>
      )}
    </>
  );
}
