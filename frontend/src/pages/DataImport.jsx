import { useState } from "react";
import { api, fmtDate, fmtNum } from "../api.js";
import { ErrorBox, useLoad } from "../components/ui.jsx";

export default function DataImport() {
  const [files, setFiles] = useState([]);
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState(null);
  const [error, setError] = useState(null);
  const history = useLoad(() => api.get("/imports"), [result]);

  async function submit() {
    setBusy(true); setError(null); setResult(null);
    const form = new FormData();
    files.forEach((f) => form.append("files", f));
    try {
      setResult(await api.upload("/imports", form));
      setFiles([]);
    } catch (e) { setError(e); } finally { setBusy(false); }
  }

  return (
    <>
      <div className="panel">
        <h3>Import clinical data</h3>
        <div className={`drop ${over ? "over" : ""}`}
          onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
          onDrop={(e) => { e.preventDefault(); setOver(false); setFiles([...e.dataTransfer.files]); }}>
          <div>Drop CSV files (Synthea export or internal layout) or a FHIR R4 Bundle (.json) here</div>
          <div className="mt"><input type="file" multiple accept=".csv,.json" onChange={(e) => setFiles([...e.target.files])} /></div>
          {files.length > 0 && <div className="mt small">{files.map((f) => f.name).join(", ")}</div>}
        </div>
        <div className="row mt">
          <button className="btn p" disabled={!files.length || busy} onClick={submit}>{busy ? "Importing… (checks run in the same transaction)" : "Import"}</button>
          <span className="muted small">Patients, encounters, observations, medications, conditions and notes are detected automatically.</span>
        </div>
      </div>
      <ErrorBox error={error} />
      {result && (
        <div className="panel">
          <h3>Import summary #{result.import_id}</h3>
          <div className="cards" style={{ gridTemplateColumns: "repeat(5,1fr)" }}>
            {[["Rows", result.rows_total], ["Accepted", result.rows_accepted], ["Converted units", result.rows_converted],
              ["Rejected", result.rows_rejected], ["New DQ issues", result.dq_issues]].map(([l, v]) => (
              <div className="card" key={l}><div className="l">{l}</div><div className="v">{fmtNum(v)}</div></div>))}
          </div>
          <div className="muted small mb">{fmtNum(result.panels_scored)} panels scored · {fmtNum(result.chunks_indexed)} note passages indexed</div>
          {result.rejections.length > 0 && (<>
            <h3>Rejection report</h3>
            <table><thead><tr><th>File section</th><th>Line</th><th>Rule</th><th>Reason</th></tr></thead>
              <tbody>{result.rejections.map((r, i) => (
                <tr key={i}><td>{r.entity}</td><td>{r.line}</td><td><b>{r.rule_id}</b></td><td>{r.reason}</td></tr>))}
              </tbody></table></>)}
        </div>
      )}
      <div className="panel">
        <h3>Import history</h3>
        <table><thead><tr><th>#</th><th>Files</th><th>Rows</th><th>Accepted</th><th>Rejected</th><th>DQ issues</th><th>Panels scored</th><th>By</th><th>Date</th></tr></thead>
          <tbody>{history.data?.map((i) => (
            <tr key={i.id}><td>{i.id}</td><td>{i.filename}</td><td>{fmtNum(i.rows_total)}</td><td>{fmtNum(i.rows_accepted)}</td>
              <td>{fmtNum(i.rows_rejected)}</td><td>{fmtNum(i.dq_issues)}</td><td>{fmtNum(i.panels_scored)}</td>
              <td>{i.username || "script"}</td><td>{fmtDate(i.created_at)}</td></tr>))}
          </tbody></table>
      </div>
    </>
  );
}
