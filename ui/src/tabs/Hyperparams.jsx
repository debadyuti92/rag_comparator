import React, { useEffect, useState } from "react";
import { api, DEFAULT_HYPERPARAMS } from "../api.js";
import RedTeamPanel from "./RedTeamPanel.jsx";

const SLIDERS = [
  { key: "chunk_size", label: "Chunk size (tokens)", min: 256, max: 1024, step: 32, note: "Selects the index built at this size. Only 512 is indexed for the demo corpus." },
  { key: "top_k", label: "Candidate pool (top_k)", min: 5, max: 20, step: 1, note: "Seed chunks and final contexts." },
  { key: "rrf_k", label: "RRF smoothing (rrf_k)", min: 10, max: 100, step: 1, note: "Hybrid only: balances dense and BM25 ranks." },
  { key: "max_hops", label: "Graph traversal radius (max_hops)", min: 1, max: 3, step: 1, note: "Graph only: how far to expand from seed entities." },
];

export default function Hyperparams({ scope, hyper, setHyper }) {
  const [traces, setTraces] = useState([]);
  const [traceMsg, setTraceMsg] = useState("");
  const [kpis, setKpis] = useState(null);

  async function loadTraces() {
    try {
      const res = await api.traces(scope.tenant_id, 100);
      setTraces(res.traces);
      setTraceMsg("");
    } catch (e) {
      setTraceMsg(e.message);
    }
  }

  useEffect(() => {
    loadTraces();
    api.kpis().then(setKpis).catch(() => setKpis(null));
  }, [scope.tenant_id]);

  const allowed = traces.filter((t) => t.red_team_status === "allowed").length;
  const blocked = traces.filter((t) => t.red_team_status === "blocked").length;
  const coverage = traces.length
    ? traces.reduce((s, t) => s + (t.citation_coverage || 0), 0) / traces.length : null;
  const emptyRetrieval = traces.filter((t) => t.context_count === 0 && t.red_team_status === "allowed").length;

  return (
    <div>
      <div className="grid-2">
        <section className="card sliders">
          <h2>Hyperparameters</h2>
          {SLIDERS.map((s) => (
            <div key={s.key}>
              <label>{s.label}: <strong>{hyper[s.key]}</strong></label>
              <input type="range" min={s.min} max={s.max} step={s.step} value={hyper[s.key]}
                     onChange={(e) => setHyper({ ...hyper, [s.key]: Number(e.target.value) })} />
              <div className="muted">{s.note}</div>
            </div>
          ))}
          <div className="row" style={{ marginTop: 12 }}>
            <button className="btn secondary" onClick={() => setHyper(DEFAULT_HYPERPARAMS)}>Reset to defaults</button>
          </div>
          <p className="muted">These values apply to the next comparison and evaluation run.</p>
        </section>

        <section className="card">
          <h2>Latest evaluation</h2>
          {kpis ? (
            <div className="grid-2">
              <Tile label="Context Recall@K" hybrid={kpis.summary.hybrid.context_recall_at_k} graph={kpis.summary.graph.context_recall_at_k} fmt={pct} />
              <Tile label="Faithfulness" hybrid={kpis.summary.hybrid.faithfulness} graph={kpis.summary.graph.faithfulness} fmt={pct} />
              <Tile label="Multi-hop accuracy" hybrid={kpis.summary.hybrid.multi_hop_accuracy} graph={kpis.summary.graph.multi_hop_accuracy} fmt={pct} />
              <Tile label="P95 latency" hybrid={kpis.summary.hybrid.p95_latency_ms} graph={kpis.summary.graph.p95_latency_ms} fmt={(v) => `${Math.round(v)} ms`} />
            </div>
          ) : <p className="muted">No evaluation run yet. Run one from Tab 6.</p>}

        </section>
      </div>

      <RedTeamPanel />

      <section className="card" style={{ marginTop: 16 }}>
        <div className="row">
          <h2 style={{ margin: 0 }}>Observability drift log</h2>
          <button className="btn secondary" onClick={loadTraces}>Refresh</button>
          <span className="muted">Last {traces.length} requests for {scope.tenant_id}</span>
        </div>
        {traceMsg && <p className="chip bad">{traceMsg}</p>}
        <div className="grid-4" style={{ marginTop: 12 }}>
          <Tile label="Allowed" value={allowed} />
          <Tile label="Blocked by guard" value={blocked} />
          <Tile label="Empty retrieval (allowed)" value={emptyRetrieval} />
          <Tile label="Mean citation coverage" value={coverage === null ? "—" : pct(coverage)} />
        </div>
        <table style={{ marginTop: 12 }}>
          <thead>
            <tr><th>Time</th><th>Pipeline</th><th>Red team</th><th className="num">Contexts</th><th className="num">Coverage</th><th className="num">Total ms</th></tr>
          </thead>
          <tbody>
            {traces.map((t, i) => (
              <tr key={i}>
                <td>{new Date(t.ts).toLocaleTimeString()}</td>
                <td><span className={`chip ${t.pipeline === "graph" ? "graph" : "hybrid"}`}>{t.pipeline}</span></td>
                <td>{t.red_team_status === "blocked" ? <span className="chip bad">blocked: {t.red_team_category}</span> : <span className="chip ok">allowed</span>}</td>
                <td className="num">{t.context_count}</td>
                <td className="num">{t.citation_coverage == null ? "—" : pct(t.citation_coverage)}</td>
                <td className="num">{Math.round(Object.values(t.stage_ms || {}).reduce((a, b) => a + b, 0))}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}

function pct(v) { return `${(v * 100).toFixed(0)}%`; }

function Tile({ label, hybrid, graph, fmt = (v) => v, value }) {
  if (value !== undefined) {
    return <div className="metric"><div className="v">{value}</div><div className="k">{label}</div></div>;
  }
  return (
    <div className="metric">
      <div className="k">{label}</div>
      <div className="row" style={{ gap: 14, marginTop: 4 }}>
        <div><div className="v" style={{ color: "var(--hybrid)" }}>{fmt(hybrid)}</div><div className="muted">Hybrid</div></div>
        <div><div className="v" style={{ color: "var(--graph)" }}>{fmt(graph)}</div><div className="muted">Graph</div></div>
      </div>
    </div>
  );
}
