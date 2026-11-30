import React, { useEffect, useState } from "react";
import { api } from "../api.js";

// Rows of the KPI table: key in the summary, label, and whether higher is better.
const METRICS = [
  { key: "context_recall_at_k", label: "Context Recall@K", higherBetter: true, fmt: pct },
  { key: "faithfulness", label: "Faithfulness (citation coverage)", higherBetter: true, fmt: pct },
  { key: "single_hop_accuracy", label: "Single-hop accuracy", higherBetter: true, fmt: pct },
  { key: "multi_hop_accuracy", label: "Multi-hop accuracy", higherBetter: true, fmt: pct },
  { key: "p95_latency_ms", label: "P95 latency", higherBetter: false, fmt: (v) => `${Math.round(v)} ms` },
  { key: "total_tokens", label: "Total tokens", higherBetter: false, fmt: (v) => v.toLocaleString() },
  { key: "unknown_citations", label: "Unverified citations", higherBetter: false, fmt: (v) => String(v) },
];

function pct(v) { return `${(v * 100).toFixed(0)}%`; }

export default function EvalMetrics({ scope }) {
  const [report, setReport] = useState(null);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);

  async function loadLatest() {
    try {
      setReport(await api.kpis());
      setMessage("");
    } catch (e) {
      setReport(null);
      setMessage(e.message);
    }
  }

  useEffect(() => { loadLatest(); }, []);

  async function seed() {
    setBusy(true);
    setMessage("Seeding the synthetic GRC corpus and building both indexes…");
    try {
      const res = await api.seedEval();
      setMessage(`Seeded ${res.documents.length} documents. Graph: ${res.graph.entities} entities, ${res.graph.edges} edges. Now run the golden set.`);
    } catch (e) {
      setMessage(`Seed failed: ${e.message}`);
    } finally {
      setBusy(false);
    }
  }

  async function run() {
    setBusy(true);
    setMessage("Running 6 golden questions through both pipelines…");
    try {
      const res = await api.runEval(scope.hyperparams);
      setReport(res);
      setMessage(`Run ${res.run_id} complete.`);
    } catch (e) {
      setMessage(`Run failed: ${e.message}`);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <section className="card">
        <h2>Evaluation metrics</h2>
        <p className="muted">Runs the golden question set through both pipelines with the current hyperparameters and scores every answer. Metrics are deterministic, with no LLM judge, so a run costs only the answers themselves.</p>
        <div className="row">
          <button className="btn secondary" disabled={busy} onClick={seed}>1. Seed demo corpus</button>
          <button className="btn" disabled={busy} onClick={run}>2. Run golden set</button>
          <button className="btn secondary" disabled={busy} onClick={loadLatest}>Reload latest</button>
        </div>
        {message && <p className="muted" role="status">{message}</p>}
      </section>

      {report && (
        <>
          <section className="card" style={{ marginTop: 16 }}>
            <div className="row">
              <h2 style={{ margin: 0 }}>KPI summary</h2>
              <span className="muted">Run {report.run_id} · {new Date(report.ran_at).toLocaleString()} · {report.summary.hybrid.questions} questions</span>
              <span className="muted">chunk {report.hyperparams.chunk_size} · top_k {report.hyperparams.top_k} · rrf_k {report.hyperparams.rrf_k} · max_hops {report.hyperparams.max_hops}</span>
            </div>
            <table style={{ marginTop: 10 }}>
              <thead>
                <tr><th>Metric</th><th className="num">Hybrid RAG</th><th className="num">Graph RAG</th><th>Better</th></tr>
              </thead>
              <tbody>
                {METRICS.map((m) => {
                  const h = report.summary.hybrid[m.key];
                  const g = report.summary.graph[m.key];
                  const winner = h === g ? "tie" : (m.higherBetter ? h > g : h < g) ? "hybrid" : "graph";
                  return (
                    <tr key={m.key}>
                      <td>{m.label}</td>
                      <td className="num">{m.fmt(h)}</td>
                      <td className="num">{m.fmt(g)}</td>
                      <td><span className={`chip ${winner === "tie" ? "" : winner}`}>{winner === "tie" ? "tie" : winner === "hybrid" ? "Hybrid" : "Graph"}</span></td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            <div className="caveat" style={{ marginTop: 12 }}>
              <strong>Read with care.</strong> The golden set has six questions on a small synthetic corpus. Both pipelines
              score 100% on accuracy and recall here, so this run does not separate them. Faithfulness is a proxy: the share of
              answer sentences that carry a valid citation. It is not a judged claim-level score.
            </div>
          </section>

          <section className="card" style={{ marginTop: 16 }}>
            <h2>Per question</h2>
            <table>
              <thead>
                <tr>
                  <th>Question</th><th>Type</th><th>Pipeline</th>
                  <th className="num">Recall@K</th><th className="num">Faithfulness</th>
                  <th>Correct</th><th className="num">Latency</th><th className="num">Tokens</th>
                </tr>
              </thead>
              <tbody>
                {report.per_question
                  .slice()
                  .sort((a, b) => a.id.localeCompare(b.id) || a.pipeline.localeCompare(b.pipeline))
                  .map((r) => (
                    <tr key={r.pipeline + r.id}>
                      <td>{r.id}</td>
                      <td>{r.type.replace("_", "-")}</td>
                      <td><span className={`chip ${r.pipeline}`}>{r.pipeline === "graph" ? "Graph" : "Hybrid"}</span></td>
                      <td className="num">{pct(r.context_recall_at_k)}</td>
                      <td className="num">{pct(r.faithfulness)}</td>
                      <td><span className={`chip ${r.answer_correct ? "ok" : "bad"}`}>{r.answer_correct ? "yes" : "no"}</span></td>
                      <td className="num">{Math.round(r.latency_ms)} ms</td>
                      <td className="num">{(r.tokens.prompt + r.tokens.completion).toLocaleString()}</td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </section>
        </>
      )}
    </div>
  );
}
