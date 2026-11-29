import { BarElement, CategoryScale, Chart, LinearScale, LineElement, PointElement, Tooltip } from "chart.js";
import { Bar, Line } from "react-chartjs-2";
import { api, fmtDate, fmtNum } from "../api.js";
import { useAuth } from "../App.jsx";
import { ErrorBox, Loading, useLoad } from "../components/ui.jsx";

Chart.register(CategoryScale, LinearScale, BarElement, LineElement, PointElement, Tooltip);

const CAT_COLORS = { conformance: "#5b8def", completeness: "#f2a23c", plausibility: "#e5534b", duplicate: "#8d6be8" };

export default function Overview() {
  const { session } = useAuth();
  const { data, error, loading } = useLoad(() => api.get("/stats/overview"), []);
  if (loading) return <Loading />;
  if (error) return <ErrorBox error={error} />;
  const c = data.counts;
  const cats = Object.keys(data.dq_by_category);
  const completePct = c.all_panels ? ((100 * c.complete_panels) / c.all_panels).toFixed(1) : "0";
  return (
    <>
      <div className="cards">
        <div className="card"><div className="l">Patients</div><div className="v">{fmtNum(c.patients)}</div>
          <div className="s">{fmtNum(c.notes)} clinical notes · {fmtNum(c.indexed_chunks)} indexed passages</div></div>
        <div className="card"><div className="l">Complete chemistry panels</div><div className="v">{fmtNum(c.complete_panels)}</div>
          <div className="s">{completePct}% of panels complete</div></div>
        <div className="card"><div className="l">Open data-quality issues</div><div className="v">{fmtNum(c.open_issues)}</div>
          <div className="s" style={{ color: "#b54708" }}>{fmtNum(c.open_high)} high severity</div></div>
        <div className="card"><div className="l">Open anomaly flags</div><div className="v">{fmtNum(c.open_flags)}</div>
          <div className="s" style={{ color: "#b42318" }}>{fmtNum(c.stale_flags)} awaiting review &gt; 7 days</div></div>
      </div>
      <div className="grid2">
        <div className="panel">
          <h3>Data-quality issues by category (open)</h3>
          <div style={{ height: 230 }}>
            <Bar data={{ labels: cats.map((k) => k[0].toUpperCase() + k.slice(1)),
              datasets: [{ data: cats.map((k) => data.dq_by_category[k]), backgroundColor: cats.map((k) => CAT_COLORS[k]),
                borderRadius: 5 }] }}
              options={{ maintainAspectRatio: false, plugins: { legend: { display: false } },
                scales: { y: { beginAtZero: true, grid: { color: "#eef1f6" } }, x: { grid: { display: false } } } }} />
          </div>
        </div>
        <div className="panel">
          <h3>Flagged panels per month</h3>
          <div style={{ height: 230 }}>
            <Line data={{ labels: data.flags_per_month.map((m) => m.month),
              datasets: [{ data: data.flags_per_month.map((m) => m.count), borderColor: "#1d6fe0", backgroundColor: "#1d6fe0",
                tension: 0.25, pointRadius: 4 }] }}
              options={{ maintainAspectRatio: false, plugins: { legend: { display: false } },
                scales: { y: { beginAtZero: true, grid: { color: "#eef1f6" } }, x: { grid: { display: false } } } }} />
          </div>
        </div>
      </div>
      {["admin", "data_manager"].includes(session.role) && (
        <div className="panel">
          <h3>Recent imports</h3>
          <table>
            <thead><tr><th>File</th><th>Rows</th><th>Accepted</th><th>Converted units</th><th>Rejected</th><th>Imported by</th><th>Date</th></tr></thead>
            <tbody>
              {data.recent_imports.length === 0 && <tr><td colSpan={7} className="muted">No imports yet</td></tr>}
              {data.recent_imports.map((i) => (
                <tr key={i.id}><td>{i.filename}</td><td>{fmtNum(i.rows_total)}</td><td>{fmtNum(i.rows_accepted)}</td>
                  <td>{fmtNum(i.rows_converted)}</td><td>{fmtNum(i.rows_rejected)}</td><td>{i.username || "script"}</td>
                  <td>{fmtDate(i.created_at)}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
