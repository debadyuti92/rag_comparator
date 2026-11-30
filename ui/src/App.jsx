import React, { lazy, Suspense, useEffect, useState } from "react";
import { api, DEFAULT_HYPERPARAMS, PRACTICE_AREAS } from "./api.js";
import IngestChat from "./tabs/IngestChat.jsx";
import Workflow from "./tabs/Workflow.jsx";
import Hyperparams from "./tabs/Hyperparams.jsx";
import LiveCompare from "./tabs/LiveCompare.jsx";
import EvalMetrics from "./tabs/EvalMetrics.jsx";

// The 3D graph pulls in three.js, so it loads on first use.
const GraphExplorer = lazy(() => import("./tabs/GraphExplorer.jsx"));

// Six tabs: the five from the spec plus a separate evaluation-metrics tab (requested).
const TABS = [
  { id: "chat", label: "1 · Ingest & Chat" },
  { id: "graph", label: "2 · Graph Explorer" },
  { id: "workflow", label: "3 · Workflow" },
  { id: "tuning", label: "4 · Hyperparams & Observability" },
  { id: "compare", label: "5 · Live Comparison" },
  { id: "eval", label: "6 · Evaluation Metrics" },
];

export default function App() {
  const [tab, setTab] = useState("compare");
  const [tenant, setTenant] = useState("eval-demo");
  const [area, setArea] = useState("grc");
  const [hyper, setHyper] = useState(DEFAULT_HYPERPARAMS);
  const [selNodes, setSelNodes] = useState([]);
  const [selEdges, setSelEdges] = useState([]);
  const [lastCompare, setLastCompare] = useState(null);
  const [apiOk, setApiOk] = useState(null);

  useEffect(() => {
    api.health().then(() => setApiOk(true)).catch(() => setApiOk(false));
  }, []);

  // Shared retrieval context: tenant, practice area, hyperparameters and Tab 2 selections.
  const scope = { tenant_id: tenant, practice_area: area, hyperparams: hyper,
                  selected_nodes: selNodes, selected_edges: selEdges };

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <span className="brand-title">Hybrid RAG vs Graph RAG</span>
          <span className="brand-sub">LangGraph · OpenRouter · Azure</span>
        </div>
        <div className="scope">
          <label>Tenant
            <input value={tenant} onChange={(e) => setTenant(e.target.value)} />
          </label>
          <label>Practice area
            <select value={area} onChange={(e) => setArea(e.target.value)}>
              {PRACTICE_AREAS.map((p) => <option key={p.id} value={p.id}>{p.label}</option>)}
            </select>
          </label>
          <span className={`api-dot ${apiOk === null ? "" : apiOk ? "ok" : "bad"}`}
                title={apiOk === false ? "API not reachable" : "API status"}>
            {apiOk === null ? "checking API" : apiOk ? "API online" : "API offline"}
          </span>
        </div>
      </header>

      <nav className="tabs" role="tablist">
        {TABS.map((t) => (
          <button key={t.id} role="tab" aria-selected={tab === t.id}
                  className={tab === t.id ? "tab active" : "tab"} onClick={() => setTab(t.id)}>
            {t.label}
          </button>
        ))}
      </nav>

      <main className="content">
        {tab === "chat" && <IngestChat scope={scope} />}
        {tab === "graph" && <Suspense fallback={<p className="muted">Loading 3D view…</p>}><GraphExplorer scope={scope} selNodes={selNodes} setSelNodes={setSelNodes}
                                           selEdges={selEdges} setSelEdges={setSelEdges} /></Suspense>}
        {tab === "workflow" && <Workflow lastCompare={lastCompare} />}
        {tab === "tuning" && <Hyperparams scope={scope} hyper={hyper} setHyper={setHyper} />}
        {tab === "compare" && <LiveCompare scope={scope} onResult={setLastCompare} />}
        {tab === "eval" && <EvalMetrics scope={scope} />}
      </main>
    </div>
  );
}
