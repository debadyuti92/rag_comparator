# Azure resources (resource group: rag-comparator, region: eastus)
Non-secret names. Secrets are in the git-ignored .env.

| Resource | Name |
|---|---|
| Storage account | ragcmpstrc1130k7 (containers: raw-docs, parsed-chunks, graph-snapshots) |
| Cosmos DB (NoSQL, vector search on) | ragcmpcosrc1130k7, database ragdb |
| Cosmos containers (partition /tenant_id, autoscale max 1000 RU/s) | chunks (1536-dim cosine, DiskANN on /embedding), entities, edges, traces |
| Azure Cache for Redis | omitted from the design (resource exists but is unused) |
| Container Registry (Basic, admin enabled) | ragcmpacrrc1130k7 |
| Log Analytics | ragcmp-logs |
| Application Insights | ragcmp-appi |
| Foundry account / project | debadyuti-foundry / rag-comparator-proj |
| Embedding deployment | text-embedding-ada-002 (1536 dims) |

Auth: key-based (no role assignments, per decision). Keys are stored as Container App secrets at deploy time.
