import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, fmtDate, qs } from "../api.js";
import { useAuth } from "../App.jsx";
import { Badge, ErrorBox, Loading, Pager, REVIEW_LABEL, useLoad } from "../components/ui.jsx";

export default function Anomalies() {
  const { session } = useAuth();
  const [params] = useSearchParams();
  const [status, setStatus] = useState("open");
  const [offset, setOffset] = useState(0);
  const [sel, setSel] = useState(params.get("flag") ? Number(params.get("flag")) : null);
  const [comment, setComment] = useState("");
  const limit = 20;
  const list = useLoad(() => api.get("/anomalies" + qs({ status, limit, offset })), [status, offset]);
  const detail = useLoad(() => (sel ? api.get(`/anomalies/${sel}`) : Promise.resolve(null)), [sel]);
  const canReview = ["admin", "data_manager"].includes(session.role);

  useEffect(() => {
    if (!sel && list.data?.items.length) setSel(list.data.items[0].id);
  }, [list.data, sel]);

  async function review(review_status) {
    await api.patch(`/anomalies/${sel}`, { review_status, comment: comment || null });
    setComment("");
    list.reload(); detail.reload();
  }

  const d = detail.data;
  return (
    <div className="split">
      <div className="panel flush">
        <div className="ph row">
          <span>Flagged panels <span className="muted" style={{ fontWeight: 400 }}>(feature-max · threshold 1.00)</span></span>
          <span className="grow" />
          <select className="f" value={status} onChange={(e) => { setStatus(e.target.value); setOffset(0); setSel(null); }}>
            {["open", "confirmed_error", "genuine_abnormal", "dismissed", "all"].map((s) => <option key={s} value={s}>{REVIEW_LABEL[s] || "All"}</option>)}
          </select>
        </div>
        <ErrorBox error={list.error} />
        {list.loading && !list.data ? <div className="ph"><Loading /></div> : (
          <table>
            <thead><tr><th>Patient</th><th>Panel date</th><th>Score</th><th>Top analyte</th></tr></thead>
            <tbody>
              {list.data?.items.length === 0 && <tr><td colSpan={4} className="muted">No flagged panels</td></tr>}
              {list.data?.items.map((f) => (
                <tr key={f.id} className={`click ${sel === f.id ? "sel" : ""}`} onClick={() => setSel(f.id)}>
                  <td>{f.patient_name}</td><td>{fmtDate(f.panel_time)}</td><td><b>{f.score_max.toFixed(2)}</b></td>
                  <td><Badge kind="hi">{f.top_analyte}</Badge></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {list.data && <Pager total={list.data.total} limit={limit} offset={offset} onChange={setOffset} />}
      </div>
      <div className="panel">
        {!sel && <div className="muted">Select a flagged panel.</div>}
        {sel && detail.loading && <Loading />}
        {d && (
          <>
            <h3><Link to={`/patients/${d.flag.patient_id}`}>{d.flag.patient_name}</Link> — panel of {fmtDate(d.flag.panel_time)}</h3>
            <div className="row mb small" style={{ gap: 24, color: "#56627a" }}>
              <div>Feature-max score: <b className="err">{d.flag.score_max.toFixed(2)}</b></div>
              <div>Average-error score: <b>{d.flag.score_avg?.toFixed(2)}</b></div>
              <div>Isolation Forest: <b>{d.flag.iforest_flagged == null ? "—" : d.flag.iforest_flagged ? "flagged" : "not flagged"}</b></div>
              <div>Model: {d.model_version}</div>
              <div>Status: <Badge kind={d.flag.review_status}>{REVIEW_LABEL[d.flag.review_status]}</Badge></div>
            </div>
            <table>
              <thead><tr><th>Analyte</th><th>Unit</th><th>This panel</th>{d.panel_dates.slice(1).map((p, i) => <th key={p}>Previous {i + 1}<div className="small muted">{p}</div></th>)}</tr></thead>
              <tbody>{d.rows.map((r) => (
                <tr key={r.feature} className={r.is_top ? "top-row" : ""}>
                  <td><b>{r.analyte}</b></td><td>{r.unit}</td><td><b>{r.values[0]}</b></td>
                  {r.values.slice(1).map((v, i) => <td key={i}>{v}</td>)}
                </tr>))}
              </tbody>
            </table>
            {d.flag.comment && <div className="muted small mt">Comment: {d.flag.comment}</div>}
            {canReview && (
              <div className="row mt">
                <button className="btn p" onClick={() => review("confirmed_error")}>Confirm data error</button>
                <button className="btn" onClick={() => review("genuine_abnormal")}>Genuine abnormal value</button>
                <button className="btn" onClick={() => review("dismissed")}>Dismiss</button>
                <input className="f grow" placeholder="Add a comment…" value={comment} onChange={(e) => setComment(e.target.value)} />
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}
