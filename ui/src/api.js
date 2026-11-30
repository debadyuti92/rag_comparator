// Thin client for the FastAPI backend. Same origin in production; proxied to :8000 in dev.

async function parse(response) {
  const text = await response.text();
  let body;
  try {
    body = JSON.parse(text);
  } catch {
    body = { detail: text };
  }
  if (!response.ok) {
    const detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    throw new Error(detail || `HTTP ${response.status}`);
  }
  return body;
}

async function postJson(path, payload) {
  return parse(await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  }));
}

export const api = {
  health: async () => parse(await fetch("/api/health")),
  ingest: async (form) => parse(await fetch("/api/ingest", { method: "POST", body: form })),
  buildGraph: (tenant_id, practice_area) => postJson("/api/graph/build", { tenant_id, practice_area }),
  graph: async (tenant_id, practice_area) =>
    parse(await fetch(`/api/graph?tenant_id=${encodeURIComponent(tenant_id)}&practice_area=${encodeURIComponent(practice_area)}`)),
  query: (payload) => postJson("/api/query", payload),
  compare: (payload) => postJson("/api/compare", payload),
  traces: async (tenant_id, limit = 100) =>
    parse(await fetch(`/api/traces?tenant_id=${encodeURIComponent(tenant_id)}&limit=${limit}`)),
  seedEval: () => postJson("/api/eval/seed", {}),
  runEval: (hyperparams) => postJson("/api/eval/run", hyperparams),
  kpis: async () => parse(await fetch("/api/kpis")),
  workflow: async () => parse(await fetch("/api/workflow")),
  redteamRun: () => postJson("/api/redteam/run", {}),
  redteamLatest: async () => parse(await fetch("/api/redteam/latest")),
};

export const DEFAULT_HYPERPARAMS = { chunk_size: 512, top_k: 10, rrf_k: 60, max_hops: 2 };

export const PRACTICE_AREAS = [
  { id: "grc", label: "Enterprise Risk & Governance (GRC)" },
  { id: "tax_kyc", label: "Tax, KYC & Statutory" },
  { id: "healthcare", label: "Healthcare Clinical & Regulatory" },
];
