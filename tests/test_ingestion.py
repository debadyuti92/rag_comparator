"""Offline tests for ingestion parsing and chunking (no Azure calls)."""
import io

import pytest

from ingestion import (
    chunk_entity_aware,
    chunk_recursive,
    doc_id_for,
    parse_bytes,
    split_sections,
    token_len,
)


def _page(text: str, blob: str = "guide.md", tenant: str = "t1", area: str = "healthcare") -> dict:
    return {
        "text": text,
        "page": 1,
        "doc_id": doc_id_for(blob),
        "blob_name": blob,
        "tenant_id": tenant,
        "practice_area": area,
    }


LONG_TEXT = "\n\n".join(
    f"Paragraph {i}. " + " ".join(f"word{i}_{j}" for j in range(120)) for i in range(30)
)


def test_recursive_chunks_respect_token_budget():
    chunks = chunk_recursive([_page(LONG_TEXT)], chunk_size=512)
    assert chunks, "expected chunks"
    assert all(c["token_count"] <= 512 for c in chunks)
    assert all(token_len(c["text"]) == c["token_count"] for c in chunks)


def test_recursive_has_overlap_between_neighbours():
    # One unbroken passage: the splitter merges word-level pieces, so 10% overlap applies to every pair.
    # Overlap is not carried across paragraph breaks (a known property of recursive splitting).
    passage = " ".join(f"w{j}" for j in range(3000))
    chunks = chunk_recursive([_page(passage)], chunk_size=256, overlap_ratio=0.10)
    assert len(chunks) > 2
    for a, b in zip(chunks, chunks[1:]):
        last_words = a["text"].split()[-5:]
        assert any(w in b["text"].split()[:40] for w in last_words)


def test_chunks_carry_tenant_and_practice_tags():
    chunks = chunk_recursive([_page(LONG_TEXT, tenant="acme", area="grc")], chunk_size=512)
    assert all(c["tenant_id"] == "acme" and c["practice_area"] == "grc" for c in chunks)
    assert all(c["doc_id"] == doc_id_for("guide.md") for c in chunks)


def test_entity_aware_bounded_to_500_tokens_and_no_overlap_flag():
    chunks = chunk_entity_aware([_page(LONG_TEXT)], chunk_size=500)
    assert chunks
    assert all(c["token_count"] <= 500 for c in chunks)
    assert all(c["strategy"] == "entity_aware" and c["chunk_size"] == 500 for c in chunks)


def test_section_paths_follow_header_hierarchy():
    md = "# Architecture\nintro\n## Hybrid RAG\nhybrid body\n## Graph RAG\ngraph body\n"
    sections = split_sections(md)
    paths = [s for s, _ in sections]
    assert paths == ["Architecture", "Architecture > Hybrid RAG", "Architecture > Graph RAG"]


def test_chunk_ids_are_deterministic():
    a = chunk_recursive([_page(LONG_TEXT)], chunk_size=512)
    b = chunk_recursive([_page(LONG_TEXT)], chunk_size=512)
    assert [c["id"] for c in a] == [c["id"] for c in b]


@pytest.mark.parametrize("size,overlap", [(0, 0), (512, 512), (512, -1)])
def test_invalid_chunk_params_rejected(size, overlap):
    from ingestion import _make_splitter

    with pytest.raises(ValueError):
        _make_splitter(size, overlap)


def test_parse_text_and_unsupported_types():
    pages = parse_bytes("policy.txt", b"hello world")
    assert pages == [{"text": "hello world", "page": 1}]
    with pytest.raises(ValueError):
        parse_bytes("image.png", b"\x89PNG")


def test_parse_docx_keeps_headings():
    from docx import Document

    doc = Document()
    doc.add_heading("Controls", level=1)
    doc.add_paragraph("Access reviews are quarterly.")
    buf = io.BytesIO()
    doc.save(buf)
    pages = parse_bytes("controls.docx", buf.getvalue())
    assert "# Controls" in pages[0]["text"]
    assert "Access reviews are quarterly." in pages[0]["text"]
