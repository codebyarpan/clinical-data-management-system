import { useEffect, useState } from "react";

export const Badge = ({ kind, children }) => <span className={`b ${kind || "muted"}`}>{children}</span>;

export const SEV_LABEL = { high: "High", medium: "Medium", low: "Low" };
export const REVIEW_LABEL = { open: "Open", confirmed_error: "Confirmed error", genuine_abnormal: "Genuine abnormal",
  dismissed: "Dismissed", resolved: "Resolved" };

export function Pager({ total, limit, offset, onChange }) {
  if (!total) return null;
  const end = Math.min(offset + limit, total);
  return (
    <div className="pager">
      Showing {offset + 1}–{end} of {total.toLocaleString()}
      <span className="grow" />
      <button className="btn" disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - limit))}>Previous</button>
      <button className="btn" disabled={end >= total} onClick={() => onChange(offset + limit)}>Next</button>
    </div>
  );
}

// Load data from an async function; re-runs when deps change.
export function useLoad(fn, deps) {
  const [state, setState] = useState({ data: null, error: null, loading: true });
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let alive = true;
    setState((s) => ({ ...s, loading: true, error: null }));
    fn().then((data) => alive && setState({ data, error: null, loading: false }))
      .catch((error) => alive && setState({ data: null, error, loading: false }));
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick]);
  return { ...state, reload: () => setTick((t) => t + 1) };
}

export const Loading = () => <div className="muted">Loading…</div>;
export const ErrorBox = ({ error }) => error ? <div className="panel err">{String(error.message || error)}</div> : null;

export function PatientPicker({ value, onChange }) {
  const [q, setQ] = useState("");
  const [items, setItems] = useState([]);
  useEffect(() => {
    const t = setTimeout(() => {
      import("../api.js").then(({ api, qs }) =>
        api.get("/patients" + qs({ search: q, limit: 20 })).then((r) => setItems(r.items)).catch(() => setItems([])));
    }, 250);
    return () => clearTimeout(t);
  }, [q]);
  return (
    <div className="row">
      <input className="f" placeholder="Search patient…" value={q} onChange={(e) => setQ(e.target.value)} />
      <select className="f" value={value || ""} onChange={(e) => onChange(e.target.value)}>
        <option value="">Select patient</option>
        {items.map((p) => (
          <option key={p.id} value={p.id}>{p.first_name} {p.last_name} ({p.gender}, b. {String(p.birth_date).slice(0, 4)})</option>
        ))}
      </select>
    </div>
  );
}
