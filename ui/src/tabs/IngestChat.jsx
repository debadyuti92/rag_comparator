import React, { useState } from "react";
import ReactMarkdown from "react-markdown";
import { api } from "../api.js";

export default function IngestChat({ scope }) {
  const [files, setFiles] = useState([]);
  const [strategy, setStrategy] = useState("recursive");
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const [pipeline, setPipeline] = useState("hybrid");
  const [question, setQuestion] = useState("");
  const [messages, setMessages] = useState([]);

  async function upload() {
    if (!files.length) return setStatus("Choose one or more files first.");
    setBusy(true);
    setStatus("Uploading, chunking and embedding…");
    try {
      const form = new FormData();
      files.forEach((f) => form.append("files", f));
      form.append("tenant_id", scope.tenant_id);
      form.append("practice_area", scope.practice_area);
      form.append("chunk_size", String(scope.hyperparams.chunk_size));
      form.append("strategy", strategy);
      const res = await api.ingest(form);
      setStatus(`Indexed ${res.chunks} chunks from ${res.files.length} file(s). Build the graph to enable Graph RAG.`);
    } catch (e) {
      setStatus(`Upload failed: ${e.message}`);
    } finally {
      setBusy(false);
    }
  }

  async function buildGraph() {
    setBusy(true);
    setStatus("Extracting triples and building the entity graph…");
    try {
      const res = await api.buildGraph(scope.tenant_id, scope.practice_area);
      setStatus(`Graph built: ${res.entities} entities, ${res.edges} edges from ${res.chunks} chunks.`);
    } catch (e) {
      setStatus(`Graph build failed: ${e.message}`);
    } finally {
      setBusy(false);
    }
  }

  async function ask() {
    const q = question.trim();
    if (q.length < 3) return;
    setQuestion("");
    setMessages((m) => [...m, { role: "user", text: q }]);
    try {
      const res = await api.query({
        query: q, tenant_id: scope.tenant_id, practice_area: scope.practice_area,
        pipeline, hyperparams: scope.hyperparams,
        selected_nodes: scope.selected_nodes, selected_edges: scope.selected_edges,
      });
      setMessages((m) => [...m, { role: "assistant", res }]);
    } catch (e) {
      setMessages((m) => [...m, { role: "error", text: e.message }]);
    }
  }

  return (
    <div className="grid-2">
      <section className="card">
        <h2>Upload documents</h2>
        <p className="muted">PDF, DOCX, Markdown or text. Files are stored under the tenant prefix in Blob storage.</p>
        <input type="file" multiple accept=".pdf,.docx,.md,.txt"
               onChange={(e) => setFiles([...e.target.files])} />
        <div className="row" style={{ marginTop: 10 }}>
          <label className="muted">Chunking for upload&nbsp;
            <select value={strategy} onChange={(e) => setStrategy(e.target.value)}>
              <option value="recursive">Hybrid: recursive, {scope.hyperparams.chunk_size} tokens</option>
              <option value="entity_aware">Graph: entity-aware, 500 tokens</option>
            </select>
          </label>
          <button className="btn" disabled={busy} onClick={upload}>Upload & index</button>
          <button className="btn secondary" disabled={busy} onClick={buildGraph}>Build entity graph</button>
        </div>
        {status && <p className="muted" role="status">{status}</p>}
        <p className="muted">Upload with the hybrid chunking to query Hybrid RAG, then with entity-aware chunking to query Graph RAG. Then build the graph.</p>
      </section>

      <section className="card">
        <h2>Ask one pipeline</h2>
        <div className="row">
          <div className="chips" role="group" aria-label="Pipeline">
            {["hybrid", "graph"].map((p) => (
              <button key={p} className={`chip ${pipeline === p ? p : ""}`} onClick={() => setPipeline(p)}>
                {p === "hybrid" ? "Hybrid RAG" : "Graph RAG"}
              </button>
            ))}
          </div>
          <span className="muted">Practice area: {scope.practice_area}</span>
        </div>
        <div className="chat" style={{ margin: "10px 0", maxHeight: 420, overflowY: "auto" }}>
          {messages.length === 0 && <p className="muted">Ask a question about the uploaded documents.</p>}
          {messages.map((m, i) => <ChatMessage key={i} message={m} />)}
        </div>
        <textarea value={question} onChange={(e) => setQuestion(e.target.value)}
                  placeholder="Ask a question…" onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(); } }} />
        <div className="row" style={{ marginTop: 8 }}>
          <button className="btn" onClick={ask}>Send</button>
        </div>
      </section>
    </div>
  );
}

function ChatMessage({ message }) {
  if (message.role === "user") return <div className="card" style={{ background: "#f3f5f8", marginBottom: 8 }}><strong>You:</strong> {message.text}</div>;
  if (message.role === "error") return <div className="chip bad" style={{ marginBottom: 8 }}>{message.text}</div>;
  const r = message.res;
  const blocked = r.red_team?.status === "blocked";
  return (
    <div className="card" style={{ marginBottom: 8 }}>
      <div className="row">
        <span className={`chip ${r.pipeline === "graph" ? "graph" : "hybrid"}`}>{r.pipeline === "graph" ? "Graph RAG" : "Hybrid RAG"}</span>
        <span className={`chip ${blocked ? "bad" : "ok"}`}>
          {blocked ? `Red team: blocked (${r.red_team.category})` : "Red team: allowed"}
        </span>
        <span className="chip">{r.citations.length} citations</span>
      </div>
      <div className="answer md" style={{ marginTop: 8 }}><ReactMarkdown>{r.answer}</ReactMarkdown></div>
      {r.unknown_citations?.length > 0 && <p className="muted">Unverified citation ids: {r.unknown_citations.join(", ")}</p>}
    </div>
  );
}
