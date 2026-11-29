import { api } from "../api.js";
import { ErrorBox, Loading, useLoad } from "../components/ui.jsx";

export default function Research() {
  const { data, error, loading } = useLoad(() => api.get("/stats/research"), []);
  if (loading) return <Loading />;
  if (error) return <ErrorBox error={error} />;
  const bands = Object.entries(data.age_gender);
  return (
    <div className="grid2">
      <div className="panel">
        <h3>Patients by age band and gender</h3>
        <table><thead><tr><th>Age band</th><th>Female</th><th>Male</th></tr></thead>
          <tbody>{bands.map(([b, g]) => <tr key={b}><td>{b}</td><td>{g.F ?? 0}</td><td>{g.M ?? 0}</td></tr>)}</tbody></table>
        <div className="muted small mt">Aggregated and de-identified; counts below 5 are suppressed.</div>
      </div>
      <div className="panel">
        <h3>Chemistry analytes (all complete and partial panels)</h3>
        <table><thead><tr><th>Analyte</th><th>Results</th><th>Mean</th><th>SD</th><th>Median</th></tr></thead>
          <tbody>{data.analytes.map((a) => <tr key={a.analyte}><td>{a.analyte}</td><td>{a.n.toLocaleString()}</td><td>{a.mean}</td><td>{a.sd}</td><td>{a.median}</td></tr>)}</tbody></table>
      </div>
    </div>
  );
}
