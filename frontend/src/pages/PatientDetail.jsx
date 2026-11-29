import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, fmtDate } from "../api.js";
import { Badge, ErrorBox, Loading, REVIEW_LABEL, SEV_LABEL, useLoad } from "../components/ui.jsx";

const TABS = ["Labs", "Medications", "Conditions", "Notes", "Encounters", "Flags & issues"];

export default function PatientDetail() {
  const { id } = useParams();
  const [tab, setTab] = useState("Labs");
  const [note, setNote] = useState(null);
  const { data, error, loading } = useLoad(() => api.get(`/patients/${id}`), [id]);
  if (loading) return <Loading />;
  if (error) return <ErrorBox error={error} />;
  const p = data.patient;
  const openNote = (nid) => api.get(`/patients/${id}/notes/${nid}`).then(setNote);
  return (
    <>
      <div className="panel row">
        <div className="grow">
          <h3 style={{ marginBottom: 4 }}>{p.first_name} {p.last_name}</h3>
          <div className="muted">{p.gender} · born {fmtDate(p.birth_date)}{p.death_date ? ` · died ${fmtDate(p.death_date)}` : ""} · ID {p.id}</div>
        </div>
        <Link className="btn p" to={`/ask?patient=${p.id}`}>Ask AI about this patient</Link>
      </div>
      <div className="panel">
        <div className="tabs">{TABS.map((t) => <button key={t} className={t === tab ? "on" : ""} onClick={() => setTab(t)}>{t}</button>)}</div>
        {tab === "Labs" && (
          <table>
            <thead><tr><th>Date</th><th>Analyte</th><th>Value</th><th>Unit</th><th>Record</th></tr></thead>
            <tbody>{data.labs.map((l) => (
              <tr key={l.id}><td>{fmtDate(l.observed_at)}</td><td>{l.is_feature ? <b>{l.analyte}</b> : l.analyte}</td>
                <td>{l.display}</td><td>{l.unit}</td><td className="muted small">lab_results #{l.id}</td></tr>))}
            </tbody>
          </table>
        )}
        {tab === "Medications" && (
          <table><thead><tr><th>Medication</th><th>Start</th><th>Stop</th></tr></thead>
            <tbody>{data.medications.map((m) => (
              <tr key={m.id}><td>{m.description}</td><td>{fmtDate(m.start_date)}</td><td>{m.stop_date ? fmtDate(m.stop_date) : <Badge kind="ok">Active</Badge>}</td></tr>))}
            </tbody></table>
        )}
        {tab === "Conditions" && (
          <table><thead><tr><th>Condition</th><th>Since</th><th>Resolved</th></tr></thead>
            <tbody>{data.conditions.map((c) => (
              <tr key={c.id}><td>{c.description}</td><td>{fmtDate(c.start_date)}</td><td>{c.stop_date ? fmtDate(c.stop_date) : "—"}</td></tr>))}
            </tbody></table>
        )}
        {tab === "Notes" && (
          <div className="grid2">
            <table><thead><tr><th>Date</th><th>Type</th><th>Preview</th></tr></thead>
              <tbody>{data.notes.map((n) => (
                <tr key={n.id} className={`click ${note?.id === n.id ? "sel" : ""}`} onClick={() => openNote(n.id)}>
                  <td>{fmtDate(n.note_date)}</td><td>{n.note_type}</td><td className="muted small">{n.preview}…</td></tr>))}
              </tbody></table>
            <div>{note ? <><div className="muted small mb">clinical_notes #{note.id} · {note.author}</div><pre className="note">{note.body}</pre></>
              : <div className="muted">Select a note to read it.</div>}</div>
          </div>
        )}
        {tab === "Encounters" && (
          <table><thead><tr><th>Date</th><th>Class</th><th>Description</th></tr></thead>
            <tbody>{data.encounters.map((e) => (
              <tr key={e.id}><td>{fmtDate(e.start_time)}</td><td>{e.encounter_class}</td><td>{e.description}</td></tr>))}
            </tbody></table>
        )}
        {tab === "Flags & issues" && (
          <div className="grid2">
            <div><h3>Anomaly flags</h3>
              <table><thead><tr><th>Panel date</th><th>Score</th><th>Top analyte</th><th>Status</th></tr></thead>
                <tbody>{data.anomaly_flags.length === 0 && <tr><td colSpan={4} className="muted">None</td></tr>}
                  {data.anomaly_flags.map((f) => (
                    <tr key={f.id}><td><Link to={`/anomalies?flag=${f.id}`}>{fmtDate(f.panel_time)}</Link></td><td>{f.score_max.toFixed(2)}</td>
                      <td>{f.top_feature}</td><td><Badge kind={f.review_status}>{REVIEW_LABEL[f.review_status]}</Badge></td></tr>))}
                </tbody></table></div>
            <div><h3>Data-quality issues</h3>
              <table><thead><tr><th>Rule</th><th>Severity</th><th>Detail</th><th>Status</th></tr></thead>
                <tbody>{data.dq_issues.length === 0 && <tr><td colSpan={4} className="muted">None</td></tr>}
                  {data.dq_issues.map((i) => (
                    <tr key={i.id}><td><b>{i.rule_id}</b></td><td><Badge kind={i.severity}>{SEV_LABEL[i.severity]}</Badge></td>
                      <td>{i.detail}</td><td><Badge kind={i.status}>{REVIEW_LABEL[i.status] || i.status}</Badge></td></tr>))}
                </tbody></table></div>
          </div>
        )}
      </div>
    </>
  );
}
