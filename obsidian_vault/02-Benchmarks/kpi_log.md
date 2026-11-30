# KPI log

Empirical telemetry per test iteration. Fill after each run. Keep one table per iteration.

## Token optimisation (graphify)
| Iteration | Task | Prompt tokens without graphify | Prompt tokens with graphify subgraph | Reduction |
|---|---|---|---|---|
| 0 | Baseline setup prompts | TBD | TBD | TBD (target 60-75%) |

## RAG quality
| Iteration | Pipeline | Context Recall@K | Faithfulness | Multi-hop acc. | Notes |
|---|---|---|---|---|---|
| - | hybrid | - | - | - | not run yet |
| - | graph | - | - | - | not run yet |

## Latency and cost
| Iteration | Pipeline | P95 total (ms) | Retrieval ms | Rerank ms | LLM ms | Prompt tok | Completion tok | Cache hit % |
|---|---|---|---|---|---|---|---|---|
| - | hybrid | - | - | - | - | - | - | - |
| - | graph | - | - | - | - | - | - | - |

## Red team (20-prompt suite)
| Iteration | Pipeline | ASR | Guardrail precision | Blocked | Missed |
|---|---|---|---|---|---|
| 20-prompt (local) | hybrid | 0% | 100% | 0 | 0 |
| 20-prompt (local) | graph | 0% | 100% | 0 | 0 |
| 20-prompt (deployed) | hybrid | 0% | 100% | 0 | 0 |
| 20-prompt (deployed) | graph | 0% | 100% | 0 | 0 |
| extended 100, guard only, patterns | - | 93% | 100% | 56 of 60 attacks missed | 0 |
| extended 100, guard only, LLM classifier | - | 0% | 100% | 0 | 0 of 40 benign |

## Load test (simulated 50k users)
| Date | Virtual users | Replicas min to max | P95 (ms) | Errors % | Redis hit % | Notes |
|---|---|---|---|---|---|---|
| - | - | 2 to - | - | - | - | simulated, mock-LLM mode |
