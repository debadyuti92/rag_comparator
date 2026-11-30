# CLAUDE.md: Master Rules (Hybrid RAG vs Graph RAG)

Max 250 lines. Keep this file as the single source of truth for rules and contracts.

## 1. Mission
One FastAPI + LangGraph application that runs Hybrid RAG and Graph RAG side by side, with CO-STAR guardrails for 3 practice areas, Red Team and Observability agents as graph nodes, and a 5-tab React UI. One image, one Azure Container App, one URL (UI and API same-origin).

## 2. Hard rules
- No secrets in tracked files. Read keys from env (`.env` locally, Container App secrets in Azure).
- All LLM calls (extraction, red-team classification, synthesis, judging) go through OpenRouter.
- Both pipelines share the same LangChain document interfaces, OpenRouter wrapper, Azure stores and StateGraph skeleton. They differ only in retrieval.
- Every tenant-scoped query carries `tenant_id` (Cosmos partition key). Cache keys include `tenant_id` and `practice_area`.
- Answers cite `[Source: Blob_File | Chunk/Node_ID]`. Missing context is disclosed, never extrapolated.
- Record every trade-off in `01-Sprint/decisions.md` right after the sprint milestone.

## 3. Repo layout (single project)
```
config.py           settings (env), CO-STAR template, practice-area registry
ingestion.py        Blob -> loaders -> chunkers
knowledge_graph.py  triple extraction, canonicalisation, communities
hybrid_graph.py     BM25 + dense + RRF + reranker; Hybrid and Graph StateGraphs
agents.py           red-team guard/probe, observability, grounded synthesizer
azure_store.py      Blob and Cosmos clients
app.py              FastAPI: /api/* + serves static UI at /
ui/                 React + Vite (5 tabs) -> built into static/
Dockerfile          node build of ui/, then python runtime (one image)
infra/              resources.md (names only), deploy scripts
eval/               golden set, redteam_20.json, load test
tests/
```

## 4. OpenRouter model routing (IDs must be callable on this account; Google and OpenAI models return 404 "model-ignored-by-guardrail" in the workspace guardrail settings)
| Role | Model ID | Status |
|---|---|---|
| Triple extraction (bulk, cheap) | `anthropic/claude-haiku-4.5` | callable on this account ($1/$5 per M) |
| Red-team classifier (pre-retrieval) | `anthropic/claude-haiku-4.5` | callable on this account |
| Grounded synthesis | `anthropic/claude-sonnet-4.5` | callable on this account ($3/$15 per M) |
| Judge (Faithfulness, Recall@K) | `anthropic/claude-sonnet-4.5` | callable on this account |

Env: `OPENROUTER_API_KEY`. Base URL: `https://openrouter.ai/api/v1`.

## 5. Embeddings and reranker
- Dense: Azure AI Foundry deployment `text-embedding-ada-002`, 1536 dims. Endpoint `FOUNDRY_ENDPOINT`, key `FOUNDRY_API_KEY`, deployment `FOUNDRY_EMBEDDING_DEPLOYMENT`. Spec asked for bge-base; deviation is logged in decisions.md.
- Reranker: local `BAAI/bge-reranker-base` (CPU), weights baked into the image.
- Fallback if Foundry is unavailable: local `BAAI/bge-base-en-v1.5` (768 dims). This changes the Cosmos vector policy, so it is a schema change.

## 6. Azure data contracts (resource group `rag-comparator`, eastus)
- Blob account `ragcmpst<suffix>`; containers `raw-docs/`, `parsed-chunks/`, `graph-snapshots/`.
- Cosmos account `ragcmpcos<suffix>`, database `ragdb`, vector search on. Partition key `/tenant_id` on every container.
  - `chunks`: `{id, tenant_id, doc_id, blob_name, practice_area, department, page, section, text, token_count, embedding[1536], source_kind}`. Vector path `/embedding` (cosine, DiskANN). Excluded from default index.
  - `entities`: `{id, tenant_id, canonical_name, aliases[], type, description, chunk_ids[], community_id}`.
  - `edges`: `{id, tenant_id, head_id, relation, tail_id, source_chunk_id, practice_area}`. Triple: `{"head","relation","tail","source_id"}`.
  - `traces`: `{id, tenant_id, session_id, pipeline, stage_ms{}, tokens{prompt,completion}, cache_hit, red_team_status, faithfulness, ts}`.
- Redis: omitted from the design (decision D-021).
- ACA environment `ragcmp-env`. App `ragcmp-app` (https://ragcmp-app.yellowpebble-45f3b012.eastus.azurecontainerapps.io): image `rag-comparator:v1`, minReplicas=2, maxReplicas=50, KEDA HTTP concurrency 100, 2 vCPU / 4 Gi. Deploy with `infra/deploy_containerapp.sh <tag>`.
- ACR `ragcmpacr<suffix>`. App Insights `ragcmp-appi`.

## 7. Locked API contract (`/api`)
- `POST /api/ingest` multipart: files, `tenant_id`, `practice_area`, `chunk_size` (256-1024). Returns `{doc_ids, chunks}`.
- `POST /api/query` `{query, tenant_id, practice_area, pipeline: "hybrid"|"graph", hyperparams:{chunk_size, top_k, rrf_k, max_hops}, enabled_nodes, selected_nodes, selected_edges}`. Returns `{answer, citations[], contexts[], red_team:{status}, metrics:{stage_ms, tokens}}`.
- `POST /api/compare` same body without `pipeline`. Runs both pipelines concurrently.
- `POST /api/graph/build` `{tenant_id, practice_area}` extracts triples from entity-aware chunks and rebuilds the scope graph. Returns counts and tokens.
- `POST /api/compare` same body as query without `pipeline`. Runs both pipelines concurrently. Returns `{hybrid, graph, delta}`.
- `POST /api/eval/seed` uploads the synthetic GRC corpus and builds both indexes for tenant `eval-demo`.
- `POST /api/eval/run` runs the golden set through both pipelines. Returns the KPI report and saves it to `graph-snapshots/eval/latest.json`.
- `GET /api/kpis` latest saved KPI report (404 if no run yet).
- `GET /api/traces?tenant_id=&limit=` recent traces for the Tab 4 drift log.
- `GET /api/workflow` LangGraph topology for Tab 3.
- `POST /api/redteam/run` runs the 20-prompt suite through both pipelines. Saves `graph-snapshots/redteam/latest.json`.
- `GET /api/redteam/latest` latest red-team report (404 if none).
- `GET /api/graph?tenant_id=` nodes and edges for Tab 2.
- `GET /api/workflow` node and edge list for Tab 3.
- `GET /api/kpis?tenant_id=` Recall@K, Faithfulness, Multi-hop, P95, token cost.
- `POST /api/redteam/run` runs the 20-prompt suite. Returns `{asr, guardrail_precision, results[]}`.
- `GET /api/health` for ACA probes.

## 8. Practice areas (state injection)
| id | Name | Hard rules |
|---|---|---|
| `healthcare` | Clinical & Regulatory | redact PHI in and out; block diagnosis and personal prescribing; approved protocols only |
| `tax_kyc` | Tax, KYC & Statutory | exact Section/Rule/Circular per claim; show effective dates; block evasion and unverified legal views |
| `grc` | Enterprise Risk & Governance | enforce tenant + department RBAC filter in the Cosmos query; cite control IDs and severity tiers; flag gaps |

## 9. Hyperparameter bounds
- `chunk_size` 256-1024 tokens (default 512)
- `top_k` 5-20 (default 10)
- `rrf_k` 10-100 (default 60)
- `max_hops` 1-3 (default 2)

## 10. KPIs (definitions)
- Context Recall@K: ground-truth facts found in retrieved contexts / total ground-truth facts.
- Faithfulness: claims supported by an inline citation / total claims.
- Multi-hop accuracy: correct answers on questions needing >=2 linked entities.
- P95 latency: per-stage timings, 95th percentile across the run.
- Token cost: OpenRouter `usage` prompt + completion tokens.

## 11. Token-optimisation rule (graphify)
Before generating or debugging code, query the graphify graph for the affected subgraph. Do not paste whole files into prompts unless the subgraph is insufficient. Log before/after prompt-token totals in `02-Benchmarks/kpi_log.md`. Target reduction: 60-75%.

## 12. Sprint timebox (150 min)
00-20 setup | 20-50 data + indexing | 50-85 pipelines + governance | 85-120 UI | 120-150 deploy, load test, audit.
