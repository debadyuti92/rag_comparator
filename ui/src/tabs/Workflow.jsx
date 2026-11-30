import React, { useEffect, useState } from "react";
import { api } from "../api.js";

// Topology comes from GET /api/workflow. Only the layout (x, y) lives here.
const W = 200, H = 58;
const POSITIONS = {
  guard: { x: 20, y: 130 }, refuse: { x: 20, y: 260 },
  hybrid: { x: 270, y: 60 }, graph: { x: 270, y: 200 },
  rerank: { x: 530, y: 130 }, synth: { x: 790, y: 130 }, observe: { x: 1040, y: 130 },
};

function edgePath(edge, nodes) {
  const a = nodes[edge.from], b = nodes[edge.to];
  if (edge.routed) {
    const x1 = a.x + W / 2, y1 = a.y + H, x2 = b.x + W / 2, y2 = b.y + H;
    return `M ${x1} ${y1} V 345 H ${x2} V ${y2}`;
  }
  return `M ${a.x + W} ${a.y + H / 2} L ${b.x} ${b.y + H / 2}`;
}

function labelPoint(edge, nodes) {
  const a = nodes[edge.from], b = nodes[edge.to];
  if (edge.routed) return { x: (a.x + b.x) / 2 + W / 2, y: 332 };
  return { x: (a.x + W + b.x) / 2, y: (a.y + b.y) / 2 + H / 2 - 6 };
}

export default function Workflow({ lastCompare }) {
  const [topology, setTopology] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api.workflow().then(setTopology).catch((e) => setError(e.message));
  }, []);

  if (error) return <section className="card"><p className="chip bad">Could not load workflow: {error}</p></section>;
  if (!topology) return <section className="card"><p className="muted">Loading workflow…</p></section>;

  const nodes = Object.fromEntries(topology.nodes.map((n) => [n.id, { ...n, ...POSITIONS[n.id] }]));
  const timings = (arm) => arm?.metrics?.stage_ms || {};
  const hybridMs = timings(lastCompare?.hybrid);
  const graphMs = timings(lastCompare?.graph);

  function timingFor(node) {
    if (!node.stage) return null;
    if (node.pipeline === "hybrid") return hybridMs[node.stage];
    if (node.pipeline === "graph") return graphMs[node.stage];
    return hybridMs[node.stage] ?? graphMs[node.stage];
  }

  return (
    <div>
      <section className="card">
        <h2>LangGraph execution workflow</h2>
        <p className="muted">
          Both pipelines share the same state machine. Only the retrieval branch differs. Timings come from the last
          comparison run in Tab 5.
        </p>
        <div className="caveat" style={{ marginBottom: 12 }}>
          Read-only. Enabling or bypassing nodes is not enforced by the backend yet, so the toggles from the spec are
          not offered here.
        </div>
        <svg className="dag" viewBox="0 0 1270 370" role="img" aria-label="LangGraph workflow diagram">
          <defs>
            <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
              <path d="M0,0 L10,5 L0,10 z" fill="#8a94a6" />
            </marker>
          </defs>
          {topology.edges.map((edge, i) => {
            const lp = labelPoint(edge, nodes);
            return (
              <g key={i}>
                <path d={edgePath(edge, nodes)} fill="none" stroke="#8a94a6" strokeWidth="1.5" markerEnd="url(#arrow)"
                      strokeDasharray={edge.planned ? "5 4" : undefined} />
                {edge.label && <text x={lp.x} y={lp.y} fontSize="11" fill="#5b6676" textAnchor="middle">{edge.label}</text>}
              </g>
            );
          })}
          {Object.values(nodes).map((n) => {
            const ms = timingFor(n);
            const planned = n.pipeline === "planned";
            const stroke = n.pipeline === "graph" ? "var(--graph)" : n.pipeline === "hybrid" ? "var(--hybrid)" : "#8a94a6";
            return (
              <g key={n.id}>
                <rect x={n.x} y={n.y} width={W} height={H} rx="8" fill={planned ? "#f3f5f8" : "#ffffff"}
                      stroke={stroke} strokeWidth="2" strokeDasharray={planned ? "5 4" : undefined} />
                <text x={n.x + 10} y={n.y + 24} fontSize="13" fontWeight="600" fill="#1b2430">{n.label}</text>
                <text x={n.x + 10} y={n.y + 42} fontSize="11" fill="#5b6676">
                  {n.sub}{ms !== undefined && ms !== null ? ` · ${Math.round(ms)} ms` : ""}
                </text>
              </g>
            );
          })}
        </svg>
        <p className="muted">Blue = Hybrid branch, teal = Graph branch, grey = shared, dashed = planned, not yet implemented.</p>
      </section>
    </div>
  );
}
