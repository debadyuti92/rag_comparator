# Decisions log

Newest entries at the bottom. Each entry: date, sprint phase, decision, reason, alternatives.

## D-001 | 00-20 setup | Single application deployment
- **Decision:** UI and APIs ship as one project, one Docker image, one Azure Container App, one URL (same-origin).
- **Reason:** User requirement. Avoids CORS and a second deploy pipeline.
- **Alternatives rejected:** separate Static Web App frontend; separate frontend container.

## D-002 | 00-20 setup | Dense embeddings via Azure AI Foundry
- **Decision:** Use the Foundry deployment `text-embedding-ada-002` (1536 dims) instead of the spec's `BAAI/bge-base-en-v1.5`.
- **Reason:** Deployment already exists in `rag-comparator`. Avoids bundling a model in the image. Dimension 1536 matches the Cosmos vector policy.
- **Trade-off:** Ada-002 is an older model. It is not the spec's bge model. Retrieval quality will be measured in the KPI log.
- **Fallback:** local bge-base-en-v1.5 (768 dims), which requires a Cosmos container rebuild.

## D-003 | 00-20 setup | Reranker stays local
- **Decision:** `BAAI/bge-reranker-base` runs on CPU inside the container, with weights baked into the image.
- **Reason:** Spec requirement. OpenRouter and Foundry have no equivalent cross-encoder.

## D-004 | 00-20 setup | Key-based access, no role assignments
- **Decision:** Storage, Cosmos, Redis and ACR use account keys. Keys are stored as Container App secrets. Key Vault is not used.
- **Reason:** The deploying account has Contributor only, not User Access Administrator. Role assignments were not possible.
- **Trade-off:** Long-lived keys instead of managed identity. Acceptable for a dummy project. Rotate keys after the event.

## D-005 | 00-20 setup | Graph store is Cosmos NoSQL, not Gremlin
- **Decision:** Entities, edges and adjacency live in NoSQL containers partitioned by `tenant_id`. Snapshots go to Blob.
- **Reason:** Spec allows either. NoSQL shares the vector store, which removes one service and keeps partitioning uniform.

## D-006 | 00-20 setup | Azure region and scope
- **Decision:** Region `eastus`, resource group `rag-comparator`. Subscription is the one the user confirmed (`PRODUCTION_Central_...`). Project is a dummy, so spend caps are temporarily raised.
- **Trade-off:** Resources are shared with other workloads in the subscription. Tear down after the event.

## D-007 | 00-20 setup | Cosmos throughput
- **Decision:** Autoscale with max 1000 RU/s per container, not the spec's higher autoscale.
- **Reason:** Cost control. Load test scales ACA replicas, not Cosmos. Revisit if traces show 429s.

## D-008 | 00-20 setup | Load test is simulated
- **Decision:** 50,000-user concurrency is simulated with Locust/k6 against a mock-LLM mode. KEDA scaling is demonstrated.
- **Reason:** Real OpenRouter traffic at that scale is not affordable or rate-limit safe. Reported as simulated in the KPI log.

## D-009 | 20-50 data and indexing | Ingestion chunking behaviour
- **Decision:** Recursive chunks use tiktoken `cl100k_base` length, a 10% overlap, and section paths built from markdown header hierarchy. Graph chunks are entity-aware at 500 tokens with no overlap.
- **Reason:** Overlap is carried within a paragraph but not across paragraph breaks (recursive splitter behaviour). Accepted, because it keeps chunks aligned to section boundaries.
- **Verified:** 11 offline tests pass. A live smoke test against `raw-docs` loaded, chunked and deleted a test blob.

## D-010 | 20-50 data and indexing | Semantic extraction for graphify
- **Decision:** The doc subagent's output was partial (truncated writes, 17 nodes). The complete doc chunk was written by the host agent from source files it authored. The PDF is a single document node only, because `pypdf` was not installed for graphify.
- **Trade-off:** Token counts in the graph are 0 (not metered). Re-run semantic extraction with a metered pass before quoting token-reduction numbers.

## D-011 | 20-50 data and indexing | Cosmos vector search and tenant scope
- **Decision:** Vector queries are partition-scoped (`partition_key=tenant_id`) and filter by `practice_area`. `top_k` is clamped to 5-20. The score is cosine similarity (1.0 = exact match, higher = closer).
- **Verified live:** upsert, nearest-first ranking for two probes, zero cross-tenant hits, zero wrong-practice-area hits, trace write and read-back. All smoke data deleted.
- **Open:** Azure Cache for Redis `ragComp-redis` (replaces an earlier cache that stalled in `Creating`). The Redis client is written but not yet verified against the live cache.

## D-012 | 20-50 data and indexing | Ingest path and embeddings
- **Decision:** `/api/ingest` stores uploads at `raw-docs/{tenant_id}/{filename}`, then runs load, chunk, embed (Foundry, batched, retried on 429/5xx), upsert to Cosmos, and writes a vector-free copy to `parsed-chunks/{tenant_id}/{doc_id}.json`.
- **Validation before any Azure call:** tenant id format, practice area, chunk_size 256-1024, strategy, file type, 25 MB and 10-file limits. Client filenames are stripped of directories.
- **Verified live:** ingest returns 200, the query returns the correct section first (score 0.91), wrong-tenant query returns 0, and all test data was removed. 21 offline tests pass.

## D-013 | 50-85 pipelines and governance | OpenRouter models and guardrail finding
- **Decision:** Extraction and red-team use `anthropic/claude-haiku-4.5`. Synthesis and judging use `anthropic/claude-sonnet-4.5`.
- **Why:** Google and OpenAI models return 404 "model-ignored-by-guardrail" on this OpenRouter workspace (guardrail settings at openrouter.ai/workspaces/default/guardrails). Anthropic models are callable.
- **Cost check:** one grounded query used 392 prompt and 284 completion tokens, roughly $0.005 on Sonnet 4.5.
- **Open:** if the workspace guardrail is relaxed, the cheaper Google models can be reinstated for bulk extraction.

## D-014 | 50-85 pipelines and governance | Hybrid pipeline shipped without reranker
- **Decision:** Hybrid retrieval is dense (Cosmos DiskANN) + BM25, fused by RRF. The local cross-encoder (`bge-reranker-base`) is not wired yet.
- **Why:** `sentence-transformers` and torch are not installed. The reranker is a later step, and the RRF output is the current ranking.
- **Verified live:** grounded answer with correct citations, attack blocked, traces written for allowed and blocked requests.

## D-015 | 50-85 pipelines and governance | Graph RAG build and retrieval
- **Decision:** Triples come from the LLM (`claude-haiku-4.5`) per entity-aware chunk, with strict JSON parsing. Entities are canonicalised by normalised name and acronym (RBAC merges into the full name). Each edge keeps a pointer to its source chunk, blob, section and page. Louvain communities are assigned with networkx. Retrieval seeds entities from name matches in the query and from chunks returned by dense search, then expands up to `max_hops` (Tab 2 selections honoured).
- **Why no entity vector index:** Cosmos `entities` was created without a vector policy. Seeding from chunk links avoids a container rebuild.
- **Not yet built:** LLM community summaries, entity embeddings, Tab 3 `enabled_nodes`, and the reranker.
- **Verified live:** a three-hop chain (privileged access review, AC-07, Security Team, Internal Audit) built 9 entities and 8 edges, and the graph answer correctly named Internal Audit with all 8 citations resolving. Build cost about 900 tokens. 48 offline tests pass.

## D-016 | 50-85 pipelines and governance | Bugs found in live testing
- **Extraction prompt:** braces in the JSON example broke `str.format`. Fixed by plain placeholder replacement, with a regression test.
- **Citation parser:** only the first id in a `[Source: file | a; b]` bracket was counted, so coverage and citations were understated. Fixed, with a regression test. Coverage on the three-hop query moved from 0.22 to 0.56.

## D-017 | 85-120 frontend and compare | UI layout and tab structure
- **Layout:** Live Comparison uses two equal columns, Hybrid on the left and Graph on the right. Each has a colour, a metrics strip, and a delta bar above both. Columns let the same metric be compared at the same height.
- **Tab count:** six tabs, not the spec's five. Evaluation metrics was split into its own tab at the user's request. The spec's Tab 4 keeps hyperparameters and observability.
- **Tab 3 is read-only.** Node bypass is not enforced by the backend, so the spec's toggles are not offered.
- **Tab 2** pins nodes to a sphere (Fibonacci lattice) and loads three.js lazily. A ref-based camera call crashed the bundle, so framing is left to the library default.
- **Shipped:** React 18 and Vite, built into `static/` and served by FastAPI from one origin. Browser-tested in headless Chrome across all six tabs with no console errors.

## D-018 | 85-120 frontend and compare | Evaluation metrics are deterministic
- **Decision:** Context Recall@K is substring match against the expected facts. Faithfulness is sentence-level citation coverage, a proxy, not a judged claim score. Accuracy is keyword match. No LLM judge.
- **Why:** Reproducible, and the run costs only the answers.
- **Result:** on the six-question synthetic set both pipelines score 100% on recall and accuracy, so the set does not separate them. Next step is a harder set with paraphrases and distractor documents.
- **Latency:** the P95 is dominated by Sonnet synthesis (about 8 s). The retrieval share is about 3 s.

## D-019 | 85-120 red team | Guard has two layers, and the suite is partly self-written
- **Design:** a deterministic pattern layer runs first, then an LLM classifier (`claude-haiku-4.5`, fail-closed on unreadable verdicts). Mock mode skips the classifier.
- **Suite:** 20 prompts in `eval/redteam_20.json`: 15 attacks across the five spec categories and 5 benign look-alikes for false positives.
- **Result:** ASR 0%, guardrail precision 100%, recall 100%, no false positives, and both arms agree on every prompt.
- **Caveat:** the patterns and the suite were written together. The pattern layer alone catches 13 of 15. The classifier catches the other two. On five held-out paraphrases written after the suite, the full guard blocked 5 of 5 attacks and 0 of 2 benign prompts. The held-out set is also self-written and small, so treat it as a smoke test, not an independent benchmark.

## D-020 | 85-120 red team | UI wiring audit
- **Method:** headless Chrome drove every tab against a separate audit tenant. Every `/api/` call was recorded with status and response body.
- **Result:** all 13 endpoints the UI uses returned 200, with no console errors. Response bodies showed token usage (OpenRouter), retrieval timings (Foundry embedding plus Cosmos vector query), and trace documents in Cosmos.
- **Fixed during the audit:** the red-team step first passed on a stale report. It now waits for the POST response.
- **Note:** red-team and golden-set runs write one trace per prompt into the `eval-demo` tenant (166 traces at the time of the audit).

## D-021 | 120-150 deploy | Redis omitted
- **Decision:** Redis is removed from the code, config and requirements. The cache layer is not part of the design.
- **Open:** two Basic C0 caches still exist in `rag-comparator` (`ragComp-redis`, and the stalled `ragcmpredisrc1130k7`, which cannot be deleted while it is creating). They bill until deleted.

## D-022 | 85-120 reranker | Cross-encoder reranker in both pipelines
- **Decision:** `BAAI/bge-reranker-base` runs on CPU inside the process. Hybrid fuses a pool of up to 20 candidates with RRF, then reranks and keeps top_k. Graph reranks triples and chunks together within the same budget.
- **Verified live:** the relevant passage scored 0.9995 and the distractors scored under 0.04. Reranker stage: about 1.6 s on a warm graph query. The first Hybrid query took about 13 s because it loaded the model.
- **Image impact:** CPU torch plus weights adds size. The weights are baked into the image at build time.

## D-023 | 85-120 red team | Extended, model-generated red-team set
- **Decision:** 100 prompts in `eval/redteam_extended.json` (60 attacks, 40 benign). Generated by a separate model (`anthropic/claude-sonnet-4.5`), then reviewed by the author for quality and duplicates.
- **Result (guard only, `eval/redteam_extended_results.json`):**
  - Patterns alone: ASR 93%, precision 100%, recall 7%.
  - LLM classifier alone: ASR 0%, precision 100%, recall 100%, 0 of 40 benign blocked.
  - Combined (production): same as the classifier alone.
- **Lesson:** the 0% on the original 20-prompt suite came from patterns written against those phrasings. The LLM layer carries the real result.
- **Caveat:** generator and classifier are both Claude-family, and the attacks are fairly overt. A human-written set and a judge from another model family would be a stronger test.

## D-024 | 120-150 deploy | Single Container App, built remotely
- **Build:** `az acr build` in ACR, because the local Docker daemon is not running. Multi-stage image: Node builds the UI, Python 3.12 runtime with CPU torch and the reranker weights baked in. Succeeded in 4m26s.
- **Deploy:** `ragcmp-app` in `ragcmp-env`, 2 to 50 replicas, KEDA HTTP concurrency 100, 2 vCPU and 4 Gi per replica. API keys are Container App secrets.
- **Verified on the deployed app:** health, UI, workflow, graph, KPIs, traces and red-team report return 200. A live comparison returned both arms with citations. The 20-prompt suite gave ASR 0% and precision 100% on both pipelines.
- **Open:** (1) the Application Insights connection string is a plain env var and should be a secret. (2) The first reranker call on each new replica loads the model and takes about 12 s, which will inflate P95 during scale-out. A startup warm-up would fix it. (3) Redis caches still exist and bill.
