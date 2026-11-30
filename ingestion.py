"""Blob -> parsers -> chunkers.

Hybrid: recursive character chunking (chunk_size tokens, 10% overlap), section headers kept.
Graph:  entity-aware chunking (500 tokens, paragraph-first, no overlap). Entity pointers are
        added later by knowledge_graph.py.

Every chunk carries tenant_id, practice_area, doc_id, blob_name, page and section, so the
Cosmos partition key and the RBAC/practice filters are set at ingestion time.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
from functools import lru_cache
from pathlib import PurePosixPath

import tiktoken
from langchain_text_splitters import RecursiveCharacterTextSplitter

from azure_store import embed_texts, get_blob_service, upsert_chunks

ENCODING = "cl100k_base"
RAW_CONTAINER = "raw-docs"
PARSED_CONTAINER = "parsed-chunks"
SUPPORTED_SUFFIXES = {".pdf", ".docx", ".md", ".txt"}
_HEADING = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
_PARA_SEPARATORS = ["\n\n", "\n", ". ", " ", ""]


@lru_cache(maxsize=1)
def _encoder() -> tiktoken.Encoding:
    return tiktoken.get_encoding(ENCODING)


def token_len(text: str) -> int:
    return len(_encoder().encode(text))


def doc_id_for(blob_name: str) -> str:
    return hashlib.sha1(blob_name.encode("utf-8")).hexdigest()[:16]


# ---------- parsing ----------

def _parse_pdf(data: bytes) -> list[dict]:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    return [
        {"text": page.extract_text() or "", "page": i + 1}
        for i, page in enumerate(reader.pages)
    ]


def _parse_docx(data: bytes) -> list[dict]:
    from docx import Document

    lines = []
    for para in Document(io.BytesIO(data)).paragraphs:
        style = (para.style.name or "") if para.style is not None else ""
        if style.startswith("Heading"):
            level = "".join(ch for ch in style if ch.isdigit()) or "1"
            lines.append(f"{'#' * int(level)} {para.text}")
        else:
            lines.append(para.text)
    return [{"text": "\n".join(lines), "page": 1}]


def _parse_text(data: bytes) -> list[dict]:
    return [{"text": data.decode("utf-8", errors="replace"), "page": 1}]


def parse_bytes(blob_name: str, data: bytes) -> list[dict]:
    suffix = PurePosixPath(blob_name).suffix.lower()
    if suffix == ".pdf":
        return _parse_pdf(data)
    if suffix == ".docx":
        return _parse_docx(data)
    if suffix in {".md", ".txt"}:
        return _parse_text(data)
    raise ValueError(f"Unsupported file type: {blob_name}")


def load_blob(blob_name: str, tenant_id: str, practice_area: str) -> list[dict]:
    """Download one blob from raw-docs and return page dicts with tenant/practice tags."""
    client = get_blob_service().get_blob_client(container=RAW_CONTAINER, blob=blob_name)
    data = client.download_blob().readall()
    doc_id = doc_id_for(blob_name)
    pages = parse_bytes(blob_name, data)
    for p in pages:
        p.update(
            doc_id=doc_id,
            blob_name=blob_name,
            tenant_id=tenant_id,
            practice_area=practice_area,
        )
    return pages


# ---------- section handling ----------

def split_sections(text: str) -> list[tuple[str, str]]:
    """Split markdown-style text into (section_path, body) pairs.

    section_path is the header hierarchy, e.g. "Architecture > Hybrid RAG". Text before
    the first header gets an empty section_path.
    """
    sections: list[tuple[str, str]] = []
    stack: list[tuple[int, str]] = []
    current_path = ""
    buf: list[str] = []

    def flush():
        body = "\n".join(buf).strip()
        if body:
            sections.append((current_path, body))
        buf.clear()

    for line in text.splitlines():
        m = _HEADING.match(line)
        if m:
            flush()
            level, title = len(m.group(1)), m.group(2).strip()
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, title))
            current_path = " > ".join(t for _, t in stack)
            buf.append(line)
        else:
            buf.append(line)
    flush()
    return sections


# ---------- chunking ----------

def _make_splitter(chunk_size: int, overlap: int) -> RecursiveCharacterTextSplitter:
    if chunk_size < 1 or overlap < 0 or overlap >= chunk_size:
        raise ValueError("chunk_size must be positive and overlap must be smaller than chunk_size")
    return RecursiveCharacterTextSplitter.from_tiktoken_encoder(
        encoding_name=ENCODING,
        chunk_size=chunk_size,
        chunk_overlap=overlap,
        separators=_PARA_SEPARATORS,
    )


def _chunks_from_pages(
    pages: list[dict], splitter: RecursiveCharacterTextSplitter, strategy: str, chunk_size: int
) -> list[dict]:
    out: list[dict] = []
    for page in pages:
        for section, body in split_sections(page["text"]):
            for piece in splitter.split_text(body):
                idx = len(out)
                chunk_key = f"{page['doc_id']}:{strategy}:{chunk_size}:{idx}"
                out.append({
                    "id": hashlib.sha1(chunk_key.encode("utf-8")).hexdigest()[:24],
                    "tenant_id": page["tenant_id"],
                    "doc_id": page["doc_id"],
                    "blob_name": page["blob_name"],
                    "practice_area": page["practice_area"],
                    "page": page["page"],
                    "section": section,
                    "text": piece,
                    "token_count": token_len(piece),
                    "chunk_index": idx,
                    "strategy": strategy,
                    "chunk_size": chunk_size,
                    "source_kind": PurePosixPath(page["blob_name"]).suffix.lower().lstrip("."),
                })
    return out


def chunk_recursive(docs: list[dict], chunk_size: int, overlap_ratio: float = 0.10) -> list[dict]:
    """Hybrid RAG chunking: recursive, token-measured, ~10% overlap, section paths kept."""
    overlap = round(chunk_size * overlap_ratio)
    splitter = _make_splitter(chunk_size, overlap)
    return _chunks_from_pages(docs, splitter, strategy="recursive", chunk_size=chunk_size)


def chunk_entity_aware(docs: list[dict], chunk_size: int = 500) -> list[dict]:
    """Graph RAG chunking: 500-token, paragraph-first, no overlap so entity spans stay whole."""
    splitter = _make_splitter(chunk_size, overlap=0)
    return _chunks_from_pages(docs, splitter, strategy="entity_aware", chunk_size=chunk_size)


# ---------- end-to-end ingest ----------

def ingest_blob(
    blob_name: str,
    tenant_id: str,
    practice_area: str,
    chunk_size: int = 512,
    strategy: str = "recursive",
) -> dict:
    """Load, chunk, embed and index one raw-docs blob. Returns a summary.

    strategy "recursive" -> Hybrid RAG chunks (chunk_size tokens, 10% overlap).
    strategy "entity_aware" -> Graph RAG chunks (500 tokens, no overlap).
    A parsed copy (without vectors) is written to parsed-chunks for audit and reprocessing.
    """
    if strategy not in {"recursive", "entity_aware"}:
        raise ValueError(f"unknown strategy: {strategy}")
    pages = load_blob(blob_name, tenant_id=tenant_id, practice_area=practice_area)
    doc_id = doc_id_for(blob_name)
    if strategy == "recursive":
        chunks = chunk_recursive(pages, chunk_size=chunk_size)
    else:
        chunks = chunk_entity_aware(pages, chunk_size=500)
    if not chunks:
        return {"blob_name": blob_name, "doc_id": doc_id, "chunks": 0}

    vectors = embed_texts([c["text"] for c in chunks])
    for chunk, vector in zip(chunks, vectors):
        chunk["embedding"] = vector
    indexed = upsert_chunks(chunks)

    parsed = [{k: v for k, v in c.items() if k != "embedding"} for c in chunks]
    get_blob_service().get_blob_client(
        container=PARSED_CONTAINER, blob=f"{tenant_id}/{doc_id}.json"
    ).upload_blob(json.dumps(parsed, ensure_ascii=False).encode("utf-8"), overwrite=True)

    return {"blob_name": blob_name, "doc_id": doc_id, "chunks": indexed}
