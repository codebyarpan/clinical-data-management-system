import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../api.js";
import { PatientPicker } from "../components/ui.jsx";

const ROUTE_LABEL = { template: "database answer", tool: "tool + Gemma 3 4B", rag: "retrieved notes + Gemma 3 4B", error: "not answered" };
const EXAMPLES = ["What was the latest potassium value?", "What medications is the patient currently taking?",
  "Summarise the notes from the last visit", "Are there any flagged lab panels for this patient?", "Why was the last medication started?"];

export default function AskAI() {
  const [params] = useSearchParams();
  const [patient, setPatient] = useState(params.get("patient") || "");
  const [q, setQ] = useState("");
  const [msgs, setMsgs] = useState([]);
  const [busy, setBusy] = useState(false);
  const [active, setActive] = useState(null);
  const end = useRef(null);
  useEffect(() => { end.current?.scrollIntoView?.({ behavior: "smooth" }); }, [msgs]);
  useEffect(() => { setMsgs([]); setActive(null); }, [patient]);

  async function send(text) {
    const question = (text ?? q).trim();
    if (!question || !patient) return;
    setQ(""); setBusy(true);
    setMsgs((m) => [...m, { role: "q", text: question }]);
    try {
      const r = await api.post("/agent/ask", { patient_id: patient, question });
      setMsgs((m) => [...m, { role: "a", ...r }]);
      setActive(r);
    } catch (e) {
      setMsgs((m) => [...m, { role: "a", answer: `Error: ${e.message}`, sources: [], route: "error" }]);
    } finally { setBusy(false); }
  }

  return (
    <div className="chat">
      <div className="panel chatbox">
        <div className="filters"><PatientPicker value={patient} onChange={setPatient} /><div className="f">Scope: records + notes of this patient only</div></div>
        <div className="msgs">
          {!patient && <div className="muted">Select a patient to start.</div>}
          {patient && msgs.length === 0 && (
            <div className="muted">Try:
              <div className="row mt">{EXAMPLES.map((e) => <button key={e} className="btn" onClick={() => send(e)}>{e}</button>)}</div>
            </div>
          )}
          {msgs.map((m, i) => m.role === "q" ? <div key={i} className="q">{m.text}</div> : (
            <div key={i} className="a" onClick={() => setActive(m)} style={{ cursor: "pointer" }}>
              {m.answer}
              <div className="meta">{ROUTE_LABEL[m.route]}{m.tool ? ` · ${m.tool}` : ""}{m.elapsed_ms != null ? ` · ${(m.elapsed_ms / 1000).toFixed(1)} s` : ""}
                {m.route !== "template" && m.route !== "error" ? " · verify against sources" : ""}</div>
            </div>))}
          {busy && <div className="a muted">Thinking…</div>}
          <div ref={end} />
        </div>
        <form className="row mt" onSubmit={(e) => { e.preventDefault(); send(); }}>
          <input className="f grow" style={{ padding: "11px 14px" }} placeholder="Ask about this patient's records or notes…"
            value={q} onChange={(e) => setQ(e.target.value)} disabled={!patient || busy} />
          <button className="btn p" style={{ padding: "10px 18px" }} disabled={!patient || busy || !q.trim()}>Send</button>
        </form>
      </div>
      <div className="panel">
        <h3>Sources</h3>
        {!active && <div className="muted small">Sources for the selected answer appear here.</div>}
        {active?.sources?.length === 0 && <div className="muted small">No sources — the answer did not use any records.</div>}
        {active?.sources?.map((s, i) => (
          <details key={i} className="src" open={i < 3}>
            <summary><b>[{i + 1}] {s.note_type || s.type.replace("_", " ")}</b>{s.note_date || s.date ? ` · ${s.note_date || s.date}` : ""}</summary>
            {s.excerpt && <div className="ex">“{s.excerpt}”</div>}
            <div className="id">{s.label || `clinical_notes #${s.note_id} · chunk ${s.chunk_id}`}{s.similarity != null ? ` · similarity ${s.similarity}` : ""}</div>
          </details>
        ))}
        {active?.retrieval && <div className="muted small">Retrieved {active.retrieval.passages} passages from {active.retrieval.searched}.</div>}
      </div>
    </div>
  );
}
