"""Offline tests for Graph RAG extraction parsing, canonicalisation, communities and traversal."""
from knowledge_graph import assign_communities, canonicalise, parse_triples, seeds_from_query, traverse


def _t(head, relation, tail, source="chunk1", blob="policy.md"):
    return {"head": head, "relation": relation, "tail": tail, "source_id": source,
            "blob_name": blob, "section": "Access", "page": 1}


def test_parse_triples_keeps_valid_and_drops_malformed():
    raw = ('Sure! {"triples": [{"head": "AC-07", "relation": "Owned By", "tail": "RBAC Admin"},'
           ' {"head": "same", "relation": "x", "tail": "SAME"}, {"head": "", "relation": "y", "tail": "z"},'
           ' "not a dict"]}')
    out = parse_triples(raw)
    assert out == [{"head": "AC-07", "relation": "owned_by", "tail": "RBAC Admin"}]


def test_parse_triples_handles_garbage():
    assert parse_triples("no json here") == []
    assert parse_triples('{"triples": ') == []


def test_acronym_merges_into_full_name():
    triples = [
        _t("Role Based Access Control", "governs", "AC-07"),
        _t("RBAC", "owned_by", "Security Team", source="chunk2"),
    ]
    entities, edges = canonicalise(triples, "t1", "grc")
    names = {e["canonical_name"] for e in entities}
    assert "RBAC" not in names
    rbac = next(e for e in entities if "Role Based Access Control" in [e["canonical_name"]] + e["aliases"]
                or "RBAC" in e["aliases"])
    assert "RBAC" in ([rbac["canonical_name"]] + rbac["aliases"])
    assert len(edges) == 2


def test_edges_keep_source_chunk_pointer_and_entities_link_back():
    triples = [_t("AC-07", "owned_by", "Security Team", source="chunkA")]
    entities, edges = canonicalise(triples, "t1", "grc")
    assert edges[0]["source_chunk_id"] == "chunkA"
    assert edges[0]["blob_name"] == "policy.md"
    assert all("chunkA" in e["chunk_ids"] for e in entities)


def test_entity_ids_are_scoped_to_tenant_and_area():
    a, _ = canonicalise([_t("AC-07", "r", "X")], "t1", "grc")
    b, _ = canonicalise([_t("AC-07", "r", "X")], "t2", "grc")
    assert {e["id"] for e in a}.isdisjoint({e["id"] for e in b})


def test_communities_assigned_to_every_entity():
    triples = [_t("A", "r", "B"), _t("B", "r", "C"), _t("X", "r", "Y", source="c2")]
    entities, edges = canonicalise(triples, "t1", "grc")
    assign_communities(entities, edges)
    assert all(isinstance(e["community_id"], int) for e in entities)
    by_name = {e["canonical_name"]: e["community_id"] for e in entities}
    assert by_name["A"] == by_name["B"] == by_name["C"]
    assert by_name["X"] != by_name["A"]


def _chain():
    triples = [
        _t("Privileged Access Review", "governed_by", "AC-07"),
        _t("AC-07", "owned_by", "Security Team"),
        _t("Security Team", "audited_by", "Internal Audit"),
    ]
    return canonicalise(triples, "t1", "grc")


def test_traverse_reaches_second_hop_with_two_hops():
    entities, edges = _chain()
    seed = {next(e["id"] for e in entities if e["canonical_name"] == "Privileged Access Review")}
    found = traverse(seed, edges, max_hops=2)
    hops = sorted(found.values())
    assert hops == [1, 2]


def test_traverse_one_hop_stops_early():
    entities, edges = _chain()
    seed = {next(e["id"] for e in entities if e["canonical_name"] == "Privileged Access Review")}
    assert list(traverse(seed, edges, max_hops=1).values()) == [1]


def test_traverse_honours_selected_edges():
    entities, edges = _chain()
    seed = {next(e["id"] for e in entities if e["canonical_name"] == "Privileged Access Review")}
    first_edge = next(e["id"] for e in edges if e["relation"] == "governed_by")
    assert set(traverse(seed, edges, max_hops=3, selected_edges={first_edge})) == {first_edge}


def test_traverse_honours_selected_nodes():
    entities, edges = _chain()
    names = {e["canonical_name"]: e["id"] for e in entities}
    seed = {names["Privileged Access Review"]}
    allowed = {names["Privileged Access Review"], names["AC-07"]}
    found = traverse(seed, edges, max_hops=3, selected_nodes=allowed)
    assert len(found) == 1  # Security Team is outside the selection, so the second hop is cut


def test_query_seeds_match_names_and_aliases():
    entities, _ = canonicalise([_t("Role Based Access Control", "r", "AC-07"), _t("RBAC", "x", "Y", source="c2")],
                               "t1", "grc")
    seeds = seeds_from_query("Who owns RBAC controls?", entities)
    assert seeds
    assert seeds_from_query("nothing relevant here", entities) == set()


def test_extract_prompt_survives_braces_in_passage(monkeypatch):
    import knowledge_graph

    captured = {}

    def fake_chat(model, messages, **kwargs):
        captured["content"] = messages[0]["content"]
        return {"text": '{"triples": []}', "prompt_tokens": 1, "completion_tokens": 1, "latency_ms": 0.0}

    monkeypatch.setattr(knowledge_graph, "chat", fake_chat)
    knowledge_graph.extract_triples("Policy {AC-07} says {x} applies")
    assert "Policy {AC-07} says {x} applies" in captured["content"]
    assert '"triples"' in captured["content"]
