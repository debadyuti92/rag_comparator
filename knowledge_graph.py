"""Graph RAG build and traversal.

Build (per tenant and practice area):
  entity-aware chunks -> LLM triples (OpenRouter, strict JSON) -> canonical entities (aliases,
  acronyms) -> edges that keep a pointer to their source chunk -> Louvain communities ->
  Cosmos `entities` and `edges` (partition tenant_id) and a JSON snapshot in Blob graph-snapshots.

Query (per request): load the scope's graph, seed entities from the query and from dense chunk
hits, expand up to max_hops over edges (honouring Tab 2 node and edge selections), and return
triples plus their source chunks.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import networkx as nx
from networkx.algorithms.community import louvain_communities

from agents import chat
from config import settings

SNAPSHOT_CONTAINER = "graph-snapshots"
MAX_TRIPLES_PER_CHUNK = 12
STOPWORDS = {"of", "and", "the", "for", "to", "in", "on", "a", "an"}

EXTRACT_PROMPT = (
    "You extract a knowledge graph from a passage of a regulated-domain document.\n"
    'Return ONLY JSON in this shape: {"triples": [{"head": "...", "relation": "...", "tail": "..."}]}\n'
    "Rules:\n"
    "- head and tail are named entities or concepts stated in the passage (controls, roles, teams,\n"
    "  policies, regulations, thresholds, dates, systems).\n"
    "- relation is a short snake_case verb phrase such as governed_by, owned_by, audited_by, requires.\n"
    f"- Use only facts stated in the passage. At most {MAX_TRIPLES_PER_CHUNK} triples. No prose outside the JSON.\n\n"
    "Passage:\n{text}\n"
)


# ---------- extraction ----------

def parse_triples(raw: str) -> list[dict[str, str]]:
    """Parse the model's JSON. Malformed or out-of-bounds triples are dropped, never guessed."""
    match = re.search(r"\{.*\}", raw, re.S)
    if not match:
        return []
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return []
    out: list[dict[str, str]] = []
    for item in (data.get("triples") or [])[:MAX_TRIPLES_PER_CHUNK]:
        if not isinstance(item, dict):
            continue
        head = str(item.get("head", "")).strip()
        tail = str(item.get("tail", "")).strip()
        relation = re.sub(r"[^a-z0-9_]+", "_", str(item.get("relation", "")).lower()).strip("_")
        if not (head and tail and relation):
            continue
        if len(head) > 120 or len(tail) > 120 or len(relation) > 40:
            continue
        if norm_key(head) == norm_key(tail):
            continue
        out.append({"head": head, "relation": relation, "tail": tail})
    return out


def extract_triples(chunk_text: str) -> tuple[list[dict[str, str]], dict[str, int]]:
    """Triples for one chunk, plus the token usage of the call."""
    result = chat(
        settings.model_extract,
        [{"role": "user", "content": EXTRACT_PROMPT.replace("{text}", chunk_text)}],
        max_tokens=700,
        temperature=0.0,
    )
    usage = {"prompt": result["prompt_tokens"], "completion": result["completion_tokens"]}
    return parse_triples(result["text"]), usage


# ---------- canonicalisation ----------

def norm_key(name: str) -> str:
    """Case, punctuation and leading 'the' insensitive key for an entity name."""
    text = re.sub(r"[^a-z0-9 ]+", " ", name.lower())
    text = re.sub(r"^\s*the\s+", "", text)
    return " ".join(text.split())


def acronym_of(key: str) -> str:
    words = [w for w in key.split() if w not in STOPWORDS]
    return "".join(w[0] for w in words) if len(words) >= 2 else ""


def _entity_id(tenant_id: str, practice_area: str, key: str) -> str:
    return hashlib.sha1(f"{tenant_id}|{practice_area}|{key}".encode("utf-8")).hexdigest()[:24]


def _edge_id(tenant_id: str, practice_area: str, head: str, relation: str, tail: str, chunk_id: str) -> str:
    raw = f"{tenant_id}|{practice_area}|{head}|{relation}|{tail}|{chunk_id}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:24]


def canonicalise(
    triples: list[dict[str, Any]],
    tenant_id: str,
    practice_area: str,
) -> tuple[list[dict], list[dict]]:
    """Merge surface forms into canonical entities, then build edges with source pointers.

    Each triple dict carries head, relation, tail, source_id (chunk id), blob_name, section, page.
    Acronyms merge into the multi-word name they abbreviate (RBAC -> role based access control).
    """
    surface: dict[str, Counter] = defaultdict(lambda: defaultdict(int))
    for t in triples:
        for side in ("head", "tail"):
            surface[norm_key(t[side])][t[side]] += 1

    keys = list(surface)
    multiword = {acronym_of(k): k for k in keys if acronym_of(k)}
    canon_key = {k: k for k in keys}
    for k in keys:
        if " " not in k and 2 <= len(k) <= 6 and k in multiword:
            canon_key[k] = multiword[k]

    entities: dict[str, dict] = {}
    for key in keys:
        target = canon_key[key]
        ent_id = _entity_id(tenant_id, practice_area, target)
        ent = entities.setdefault(ent_id, {
            "id": ent_id, "tenant_id": tenant_id, "practice_area": practice_area,
            "canonical_name": None, "aliases": set(), "chunk_ids": set(), "_forms": defaultdict(int),
        })
        for form, count in surface[key].items():
            ent["_forms"][form] += count
            ent["aliases"].add(form)

    for t in triples:
        for side in ("head", "tail"):
            key = canon_key[norm_key(t[side])]
            entities[_entity_id(tenant_id, practice_area, key)]["chunk_ids"].add(t["source_id"])

    for ent in entities.values():
        forms = ent.pop("_forms")
        ent["canonical_name"] = max(forms, key=lambda f: (forms[f], len(f)))
        ent["aliases"] = sorted(ent["aliases"] - {ent["canonical_name"]})
        ent["chunk_ids"] = sorted(ent["chunk_ids"])

    edges: dict[str, dict] = {}
    for t in triples:
        head_id = _entity_id(tenant_id, practice_area, canon_key[norm_key(t["head"])])
        tail_id = _entity_id(tenant_id, practice_area, canon_key[norm_key(t["tail"])])
        if head_id == tail_id:
            continue
        edge_id = _edge_id(tenant_id, practice_area, head_id, t["relation"], tail_id, t["source_id"])
        edges.setdefault(edge_id, {
            "id": edge_id, "tenant_id": tenant_id, "practice_area": practice_area,
            "head_id": head_id, "head_name": entities[head_id]["canonical_name"],
            "relation": t["relation"],
            "tail_id": tail_id, "tail_name": entities[tail_id]["canonical_name"],
            "source_chunk_id": t["source_id"], "blob_name": t.get("blob_name"),
            "section": t.get("section"), "page": t.get("page"),
        })
    return list(entities.values()), list(edges.values())


def assign_communities(entities: list[dict], edges: list[dict], seed: int = 42) -> None:
    """Louvain communities over the undirected entity graph. Writes community_id in place."""
    g = nx.Graph()
    g.add_nodes_from(e["id"] for e in entities)
    g.add_edges_from((e["head_id"], e["tail_id"]) for e in edges)
    if g.number_of_edges() == 0:
        for e in entities:
            e["community_id"] = 0
        return
    membership = {}
    for idx, members in enumerate(louvain_communities(g, seed=seed)):
        for node in members:
            membership[node] = idx
    for e in entities:
        e["community_id"] = membership.get(e["id"], -1)


# ---------- build (touches Cosmos, Blob and OpenRouter) ----------

def build_graph(tenant_id: str, practice_area: str, workers: int = 6) -> dict[str, Any]:
    """Extract, canonicalise and persist the graph for one tenant and practice area.

    Only entity-aware chunks are used. The previous graph for the scope is deleted first, so the
    result reflects the current corpus.
    """
    from azure_store import (
        delete_scope_documents, fetch_scope_documents, get_blob_service, upsert_documents,
    )

    chunks = [c for c in fetch_scope_documents("chunks", tenant_id, practice_area)
              if c.get("strategy") == "entity_aware"]
    if not chunks:
        return {"chunks": 0, "triples": 0, "entities": 0, "edges": 0, "tokens": {"prompt": 0, "completion": 0}}

    def work(chunk: dict) -> tuple[list[dict], dict[str, int]]:
        triples, usage = extract_triples(chunk["text"])
        for t in triples:
            t.update(source_id=chunk["id"], blob_name=chunk["blob_name"],
                     section=chunk.get("section"), page=chunk.get("page"))
        return triples, usage

    all_triples: list[dict] = []
    tokens = {"prompt": 0, "completion": 0}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for triples, usage in pool.map(work, chunks):
            all_triples.extend(triples)
            tokens["prompt"] += usage["prompt"]
            tokens["completion"] += usage["completion"]

    entities, edges = canonicalise(all_triples, tenant_id, practice_area)
    assign_communities(entities, edges)

    delete_scope_documents("edges", tenant_id, practice_area)
    delete_scope_documents("entities", tenant_id, practice_area)
    upsert_documents("entities", entities)
    upsert_documents("edges", edges)

    snapshot = {"tenant_id": tenant_id, "practice_area": practice_area,
                "entities": entities, "edges": edges}
    get_blob_service().get_blob_client(
        container=SNAPSHOT_CONTAINER, blob=f"{tenant_id}/{practice_area}.json"
    ).upload_blob(json.dumps(snapshot, ensure_ascii=False).encode("utf-8"), overwrite=True)

    return {"chunks": len(chunks), "triples": len(all_triples),
            "entities": len(entities), "edges": len(edges), "tokens": tokens}


# ---------- query-time traversal (pure, unit-tested) ----------

def traverse(
    seed_ids: set[str],
    edges: list[dict],
    max_hops: int,
    selected_nodes: set[str] | None = None,
    selected_edges: set[str] | None = None,
) -> dict[str, int]:
    """Breadth-first expansion over undirected edges. Returns {edge_id: hop_at_which_found}.

    Tab 2 selections restrict the walk: a non-empty selected_edges keeps only those edges, and a
    non-empty selected_nodes keeps only nodes in that set (seeds are always allowed).
    """
    adjacency: dict[str, list[dict]] = defaultdict(list)
    for e in edges:
        if selected_edges and e["id"] not in selected_edges:
            continue
        adjacency[e["head_id"]].append(e)
        adjacency[e["tail_id"]].append(e)

    visited = set(seed_ids)
    frontier = set(seed_ids)
    found: dict[str, int] = {}
    for hop in range(1, max_hops + 1):
        nxt: set[str] = set()
        for node in frontier:
            for e in adjacency.get(node, []):
                other = e["tail_id"] if e["head_id"] == node else e["head_id"]
                if selected_nodes and other not in selected_nodes and other not in seed_ids:
                    continue
                found.setdefault(e["id"], hop)
                if other not in visited:
                    visited.add(other)
                    nxt.add(other)
        frontier = nxt
        if not frontier:
            break
    return found


def seeds_from_query(query: str, entities: list[dict]) -> set[str]:
    """Entities whose canonical name or alias appears in the query (normalised substring match)."""
    q = f" {norm_key(query)} "
    seeds = set()
    for ent in entities:
        names = [ent["canonical_name"], *ent.get("aliases", [])]
        if any(len(norm_key(n)) >= 3 and f" {norm_key(n)} " in q for n in names):
            seeds.add(ent["id"])
    return seeds


def load_scope_graph(tenant_id: str, practice_area: str) -> tuple[list[dict], list[dict]]:
    from azure_store import fetch_scope_documents

    return (fetch_scope_documents("entities", tenant_id, practice_area),
            fetch_scope_documents("edges", tenant_id, practice_area))
