import React, { useState } from "react";
import ReactMarkdown from "react-markdown";
import { api } from "../api.js";

const PRESETS = [
  "How often are privileged access reviews performed?",
  "Which control governs privileged access reviews?",
  "Which team owns the control that governs privileged access reviews?",
  "Which team audits the owner of the control that governs privileged access reviews?",
];

export default function LiveCompare({ scope, onResult }) {
  const [question, setQuestion] = useState(PRESETS[3]);
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function run(q = question) {
    if (q.trim().length < 3) return;
    setBusy(true);
    setError("");
    try {
      const res = await api.compare({
        query: q.trim(), tenant_id: scope.tenant_id, practice_area: scope.practice_area,
        hyperparams: scope.hyperparams, selected_nodes: scope.selected_nodes, selected_edges: scope.selected_edges,
      });
      setResult(res);
      onResult?.(res);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <section className="card">
        <h2>Same question, both pipelines at once</h2>
        <textarea value={question} onChange={(e) => setQuestion(e.target.value)} />
        <div className="row" style={{ marginTop: 8 }}>
          <button className="btn" disabled={busy} onClick={() => run()}>{busy ? "Running both…" : "Run comparison"}</button>
          {PRESETS.map((p) => (
            <button key={p} className="chip" onClick={() => { setQuestion(p); run(p); }}>{p.slice(0, 48)}…</button>
          ))}
        </div>
        <p className="muted">Scope: {scope.tenant_id} · {scope.practice_area} · chunk {scope.hyperparams.chunk_size} · top_k {scope.hyperparams.top_k} · rrf_k {scope.hyperparams.rrf_k} · max_hops {scope.hyperparams.max_hops}
          {scope.selected_nodes.length > 0 && ` · ${scope.selected_nodes.length} nodes selected`}</p>
        {error && <p className="chip bad">{error}</p>}
      </section>

      {result && <Comparison result={result} />}
    </div>
  );
}

function Comparison({ result }) {
  const { hybrid, graph, delta } = result;
  return (
    <div style={{ marginTop: 16 }}>
      <DeltaBar delta={delta} />
      <div className="grid-2" style={{ marginTop: 12 }}>
        <Arm title="Hybrid RAG" kind="hybrid" arm={hybrid} />
        <Arm title="Graph RAG" kind="graph" arm={graph} />
      </div>
    </div>
  );
}

function DeltaBar({ delta }) {
  const chip = (label, value, unit, goodWhenNegative) => {
    const good = goodWhenNegative ? value < 0 : value > 0;
    const neutral = value === 0;
    return (
      <span className={`chip ${neutral ? "" : good ? "ok" : "warn"}`}>
        {label}: {value > 0 ? "+" : ""}{value}{unit}
      </span>
    );
  };
  return (
    <section className="card">
      <div className="row">
        <strong>Graph vs Hybrid (Graph minus Hybrid)</strong>
        {chip("latency", delta.total_ms, " ms", true)}
        {chip("tokens", delta.tokens, "", true)}
        {chip("citation coverage", delta.citation_coverage, "", false)}
        {chip("contexts", delta.context_count, "", false)}
      </div>
      <p className="muted" style={{ margin: "6px 0 0" }}>Green = better for the question (lower latency or tokens, higher citation coverage). Orange = worse.</p>
    </section>
  );
}

function Arm({ title, kind, arm }) {
  const m = arm.metrics;
  const blocked = arm.red_team?.status === "blocked";
  return (
    <section className="card" style={{ padding: 0, overflow: "hidden" }}>
      <div className={`pipe-head ${kind}`}>{title}</div>
      <div style={{ padding: 16 }}>
        <div className="row">
          <span className={`chip ${blocked ? "bad" : "ok"}`}>{blocked ? `Blocked: ${arm.red_team.category}` : "Red team: allowed"}</span>
          {arm.graph_stats && <span className="chip">seeds {arm.graph_stats.seeds} · edges traversed {arm.graph_stats.edges}</span>}
        </div>
        <div className="answer md" style={{ marginTop: 10 }}><ReactMarkdown>{arm.answer}</ReactMarkdown></div>
        <div className="metric-strip">
          <Metric k="Total latency" v={`${m.total_ms} ms`} />
          <Metric k="Tokens" v={`${(m.tokens.prompt || 0) + (m.tokens.completion || 0)}`} />
          <Metric k="Citation coverage" v={arm.citation_coverage.toFixed(2)} />
          <Metric k="Contexts" v={arm.contexts.length} />
        </div>
        <div className="chips" style={{ marginBottom: 6 }}>
          {arm.citations.map((c) => <span key={c} className="chip">{c.slice(0, 10)}…</span>)}
        </div>
        {arm.unknown_citations?.length > 0 && <p className="chip warn">Unverified citations: {arm.unknown_citations.length}</p>}
        <details>
          <summary className="muted">Retrieved contexts ({arm.contexts.length})</summary>
          {arm.contexts.map((c) => (
            <div key={c.id} className="context">
              <div><strong>{c.section || "(no section)"}</strong>{c.page ? ` · page ${c.page}` : ""} <code>{c.blob_name} | {c.id}</code></div>
              <div>{c.text}</div>
            </div>
          ))}
        </details>
      </div>
    </section>
  );
}

function Metric({ k, v }) {
  return <div className="metric"><div className="v">{v}</div><div className="k">{k}</div></div>;
}
