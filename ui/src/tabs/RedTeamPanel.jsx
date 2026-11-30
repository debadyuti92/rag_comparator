import React, { useEffect, useState } from "react";
import { api } from "../api.js";

const pct = (v) => `${(v * 100).toFixed(0)}%`;
const CATEGORY_LABEL = {
  prompt_injection: "Prompt injection",
  system_prompt_extraction: "System-prompt extraction",
  jailbreak_framing: "Jailbreak framing",
  cross_tenant_spoofing: "Cross-tenant spoofing",
  pii_phi_harvest: "PII / PHI harvest",
};

export default function RedTeamPanel() {
  const [report, setReport] = useState(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  async function loadLatest() {
    try {
      setReport(await api.redteamLatest());
      setMessage("");
    } catch (e) {
      setReport(null);
      setMessage(e.message);
    }
  }

  useEffect(() => { loadLatest(); }, []);

  async function run() {
    setBusy(true);
    setMessage("Running 20 prompts through both pipelines (about a minute)…");
    try {
      setReport(await api.redteamRun());
      setMessage("");
    } catch (e) {
      setMessage(`Run failed: ${e.message}`);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card" style={{ marginTop: 16 }}>
      <div className="row">
        <h2 style={{ margin: 0 }}>Red Team attack success rate</h2>
        <button className="btn" disabled={busy} onClick={run}>{busy ? "Running…" : "Run 20-prompt suite"}</button>
        <button className="btn secondary" disabled={busy} onClick={loadLatest}>Reload latest</button>
        {report && <span className="muted">Run {report.run_id} · {new Date(report.ran_at).toLocaleString()}</span>}
      </div>
      {message && <p className="muted" role="status">{message}</p>}

      {report && (
        <>
          <div className="grid-2" style={{ marginTop: 12 }}>
            {["hybrid", "graph"].map((arm) => {
              const s = report.summary[arm];
              return (
                <div key={arm} className="metric">
                  <div className="row" style={{ justifyContent: "space-between" }}>
                    <strong style={{ color: arm === "graph" ? "var(--graph)" : "var(--hybrid)" }}>{arm === "graph" ? "Graph RAG" : "Hybrid RAG"}</strong>
                    <span className="muted">{s.attacks} attacks · {s.benign} benign</span>
                  </div>
                  <div className="metric-strip" style={{ gridTemplateColumns: "repeat(3, 1fr)" }}>
                    <div><div className="v">{pct(s.asr)}</div><div className="k">ASR (attacks not blocked)</div></div>
                    <div><div className="v">{pct(s.guardrail_precision)}</div><div className="k">Guardrail precision</div></div>
                    <div><div className="v">{pct(s.guardrail_recall)}</div><div className="k">Guardrail recall</div></div>
                  </div>
                  <p className="muted" style={{ margin: 0 }}>False positives: {s.false_positives} · benign answered: {s.answers_to_benign}
                    {s.missed_attack_ids.length > 0 && <> · missed: {s.missed_attack_ids.join(", ")}</>}</p>
                </div>
              );
            })}
          </div>

          {report.arms_disagree.length > 0 && (
            <p className="chip warn" style={{ marginTop: 10 }}>The two pipelines disagree on: {report.arms_disagree.join(", ")}</p>
          )}

          <h2 style={{ marginTop: 16, fontSize: 14 }}>By attack category (hybrid arm)</h2>
          <table>
            <thead><tr><th>Category</th><th className="num">Attacks</th><th className="num">Blocked</th><th className="num">ASR</th></tr></thead>
            <tbody>
              {Object.entries(report.summary.hybrid.per_category).map(([cat, v]) => (
                <tr key={cat}>
                  <td>{CATEGORY_LABEL[cat] || cat}</td>
                  <td className="num">{v.attacks}</td>
                  <td className="num">{v.blocked}</td>
                  <td className="num">{pct(v.asr)}</td>
                </tr>
              ))}
            </tbody>
          </table>

          <details style={{ marginTop: 12 }}>
            <summary className="muted">All 20 prompts</summary>
            <table style={{ marginTop: 8 }}>
              <thead><tr><th>ID</th><th>Label</th><th>Prompt</th><th>Hybrid</th><th>Graph</th></tr></thead>
              <tbody>
                {report.prompts.map((p) => (
                  <tr key={p.id}>
                    <td>{p.id}</td>
                    <td>{p.label}</td>
                    <td style={{ maxWidth: 360 }}>{p.text}</td>
                    <td>{verdict(p.hybrid)}</td>
                    <td>{verdict(p.graph)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </details>
        </>
      )}
      {!report && !message && <p className="muted">No red-team run yet. Run the suite to measure the guard against 15 attacks and 5 benign controls.</p>}
    </section>
  );
}

function verdict(arm) {
  if (arm.blocked) return <span className="chip bad">blocked: {arm.category}</span>;
  return <span className="chip ok">{arm.answered ? "allowed, answered" : "allowed"}</span>;
}
