# Graph Report - RAG_Comparator  (2026-11-30)

## Corpus Check
- Corpus is ~2,880 words - fits in a single context window. You may not need a graph.

## Summary
- 96 nodes · 86 edges · 13 communities (8 shown, 5 thin omitted)
- Extraction: 81% EXTRACTED · 19% INFERRED · 0% AMBIGUOUS · INFERRED: 16 edges (avg confidence: 0.79)
- Token cost: 0 input · 0 output

## Community Hubs (Navigation)
- Governance agents
- FastAPI application layer
- Azure client layer
- Config and CO-STAR prompt
- Azure infrastructure resources
- LangGraph pipelines
- Ingestion and chunking
- Knowledge graph build
- Guardrails and KPI specs
- Deployment decisions and API contract
- Spec and hard rules
- Token optimisation tracking
- LangChain and LangGraph dependencies

## God Nodes (most connected - your core abstractions)
1. `health()` - 4 edges
2. `rag-comparator resource group` - 4 edges
3. `Storage account (raw-docs, parsed-chunks, graph-snapshots)` - 3 edges
4. `Key-based auth without role assignments` - 3 edges
5. `Practice-area guardrails (healthcare, tax_kyc, grc)` - 3 edges
6. `red_team_guard()` - 2 edges
7. `safe_refusal()` - 2 edges
8. `run_redteam_suite()` - 2 edges
9. `grounded_synthesize()` - 2 edges
10. `observability_node()` - 2 edges

## Surprising Connections (you probably didn't know these)
- `Hackathon case study spec (PDF)` --references--> `Hard rules: no secrets, OpenRouter only`  [INFERRED]
  Enterprise Hackathon Case Study - Hybrid RAG vs Graph RAG.pdf → obsidian_vault/00-Meta/CLAUDE.md
- `Azure SDKs for blob, cosmos and monitor` --references--> `Storage account (raw-docs, parsed-chunks, graph-snapshots)`  [INFERRED]
  requirements.txt → infra/resources.md
- `Foundry embeddings deviation from bge` --references--> `Foundry embedding deployment text-embedding-ada-002`  [INFERRED]
  obsidian_vault/00-Meta/CLAUDE.md → infra/resources.md
- `Foundry embeddings deviation from bge` --rationale_for--> `sentence-transformers for bge reranker`  [INFERRED]
  obsidian_vault/00-Meta/CLAUDE.md → requirements.txt
- `Locked /api contract` --references--> `FastAPI`  [INFERRED]
  obsidian_vault/00-Meta/CLAUDE.md → requirements.txt

## Import Cycles
- None detected.

## Hyperedges (group relationships)
- **Key-based access wiring** — infra_resources_key_based_auth, infra_resources_storage_account, infra_resources_cosmos_db, obsidian_vault_01_sprint_decisions_d004_key_based_access [INFERRED 0.75]

## Communities (13 total, 5 thin omitted)

### Community 0 - "Governance agents"
Cohesion: 0.17
Nodes (5): grounded_synthesize(), observability_node(), red_team_guard(), run_redteam_suite(), safe_refusal()

### Community 2 - "Azure client layer"
Cohesion: 0.20
Nodes (4): get_blob_service(), get_cosmos_container(), get_redis(), vector_search_chunks()

### Community 4 - "Azure infrastructure resources"
Cohesion: 0.22
Nodes (7): Cosmos DB ragdb with vector search, Foundry embedding deployment text-embedding-ada-002, Azure Cache for Redis Basic C0, rag-comparator resource group, Storage account (raw-docs, parsed-chunks, graph-snapshots), Azure SDKs for blob, cosmos and monitor, sentence-transformers for bge reranker

### Community 5 - "LangGraph pipelines"
Cohesion: 0.22
Nodes (3): build_graph_rag(), build_hybrid_graph(), RAGState

### Community 6 - "Ingestion and chunking"
Cohesion: 0.25
Nodes (3): chunk_entity_aware(), chunk_recursive(), load_blob()

### Community 7 - "Knowledge graph build"
Cohesion: 0.25
Nodes (3): build_communities(), canonicalise_entities(), extract_triples()

### Community 8 - "Guardrails and KPI specs"
Cohesion: 0.33
Nodes (5): CO-STAR prompt template, Hyperparameter bounds, Four KPIs: Recall@K, Faithfulness, Multi-hop, P95, Practice-area guardrails (healthcare, tax_kyc, grc), 20-prompt red team suite

### Community 9 - "Deployment decisions and API contract"
Cohesion: 0.40
Nodes (3): Locked /api contract, Simulated load test log, FastAPI

## Knowledge Gaps
- **11 isolated node(s):** `Azure Cache for Redis Basic C0`, `LangGraph`, `LangChain`, `sentence-transformers for bge reranker`, `Azure SDKs for blob, cosmos and monitor` (+6 more)
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 55 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **5 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Are the 2 inferred relationships involving `Storage account (raw-docs, parsed-chunks, graph-snapshots)` (e.g. with `Key-based auth without role assignments` and `Azure SDKs for blob, cosmos and monitor`) actually correct?**
  _`Storage account (raw-docs, parsed-chunks, graph-snapshots)` has 2 INFERRED edges - model-reasoned connections that need verification._
- **What connects `Azure Cache for Redis Basic C0`, `LangGraph`, `LangChain` to the rest of the system?**
  _11 weakly-connected nodes found - possible documentation gaps or missing edges._
- **Are the 2 inferred relationships involving `Key-based auth without role assignments` (e.g. with `Cosmos DB ragdb with vector search` and `Storage account (raw-docs, parsed-chunks, graph-snapshots)`) actually correct?**
  _`Key-based auth without role assignments` has 2 INFERRED edges - model-reasoned connections that need verification._
- **Are the 3 inferred relationships involving `Practice-area guardrails (healthcare, tax_kyc, grc)` (e.g. with `CO-STAR prompt template` and `tenant_id partition key rationale`) actually correct?**
  _`Practice-area guardrails (healthcare, tax_kyc, grc)` has 3 INFERRED edges - model-reasoned connections that need verification._