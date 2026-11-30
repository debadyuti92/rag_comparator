import React, { useEffect, useMemo, useState } from "react";
import ForceGraph3D from "react-force-graph-3d";
import { api } from "../api.js";

// Nodes sit on a sphere (Fibonacci lattice) so the corpus reads as a spherical map.
function spherePositions(count, radius = 120) {
  const golden = Math.PI * (3 - Math.sqrt(5));
  return Array.from({ length: count }, (_, i) => {
    const y = count === 1 ? 0 : 1 - (2 * i) / (count - 1);
    const r = Math.sqrt(1 - y * y);
    const theta = golden * i;
    return { x: radius * r * Math.cos(theta), y: radius * y, z: radius * r * Math.sin(theta) };
  });
}

// Aliases that differ from the canonical name only by case are the same entity; hide them.
function visibleAliases(node) {
  return (node.aliases || []).filter((a) => a.toLowerCase() !== node.label.toLowerCase());
}

export default function GraphExplorer({ scope, selNodes, setSelNodes, selEdges, setSelEdges }) {
  const [data, setData] = useState(null);
  const [message, setMessage] = useState("");

  async function load() {
    try {
      setData(await api.graph(scope.tenant_id, scope.practice_area));
      setMessage("");
    } catch (e) {
      setMessage(e.message);
    }
  }

  useEffect(() => { load(); }, [scope.tenant_id, scope.practice_area]);


  const graph = useMemo(() => {
    if (!data) return null;
    const pos = spherePositions(data.nodes.length);
    const nodes = data.nodes.map((n, i) => ({
      id: n.id, label: n.label, chunks: n.chunk_count,
      x: pos[i].x, y: pos[i].y, z: pos[i].z,
      fx: pos[i].x, fy: pos[i].y, fz: pos[i].z, // pinned to the sphere
    }));
    const links = data.edges.map((e) => ({ id: e.id, source: e.source, target: e.target, relation: e.relation }));
    return { nodes, links };
  }, [data]);

  const nodeSel = new Set(selNodes);
  const edgeSel = new Set(selEdges);
  const selecting = selNodes.length > 0;

  function toggle(list, setList, id) {
    setList(list.includes(id) ? list.filter((x) => x !== id) : [...list, id]);
  }

  if (message) return <section className="card"><p className="chip bad">{message}</p><p className="muted">Build the graph from Tab 1 first.</p></section>;
  if (!graph) return <section className="card"><p className="muted">Loading graph…</p></section>;
  if (graph.nodes.length === 0) return <section className="card"><p className="muted">No entities for this scope yet. Upload entity-aware documents and build the graph in Tab 1.</p></section>;

  return (
    <div className="grid-2" style={{ gridTemplateColumns: "2fr 1fr" }}>
      <section className="card" style={{ padding: 0, overflow: "hidden", height: 620 }}>
        <ForceGraph3D
          graphData={graph}
          width={860}
          height={620}
          backgroundColor="#ffffff"
          nodeLabel={(n) => `${n.label} (${n.chunks} chunks)`}
          nodeColor={(n) => (nodeSel.has(n.id) ? "#0f766e" : selecting ? "#c3cad6" : "#1d4ed8")}
          nodeVal={(n) => (nodeSel.has(n.id) ? 4 : 2)}
          linkLabel={(l) => l.relation}
          linkColor={(l) => (edgeSel.has(l.id) ? "#0f766e" : "#9aa4b5")}
          linkWidth={(l) => (edgeSel.has(l.id) ? 3 : 1)}
          linkDirectionalArrowLength={3}
          linkDirectionalArrowRelPos={1}
          onNodeClick={(n) => toggle(selNodes, setSelNodes, n.id)}
          onLinkClick={(l) => toggle(selEdges, setSelEdges, l.id)}
        />
      </section>

      <section className="card">
        <h2>Selection</h2>
        <p className="muted">Click a node or edge to select it. Selected items form the subgraph used by Graph RAG. With nothing selected, the whole graph is used.</p>
        <p><strong>{selNodes.length}</strong> nodes · <strong>{selEdges.length}</strong> edges selected</p>
        <div className="row">
          <button className="btn secondary" onClick={() => { setSelNodes([]); setSelEdges([]); }}>Clear selection</button>
        </div>
        <h2 style={{ marginTop: 16 }}>Entities</h2>
        <div style={{ maxHeight: 300, overflowY: "auto" }}>
          {data.nodes.map((n) => (
            <label key={n.id} className="row" style={{ fontSize: 13, padding: "3px 0" }}>
              <input type="checkbox" checked={nodeSel.has(n.id)} onChange={() => toggle(selNodes, setSelNodes, n.id)} />
              {n.label}
              {visibleAliases(n).length > 0 && <span className="muted">· aliases: {visibleAliases(n).join(", ")}</span>}
            </label>
          ))}
        </div>
        <p className="muted" style={{ marginTop: 10 }}>{data.nodes.length} entities · {data.edges.length} relations</p>
      </section>
    </div>
  );
}
