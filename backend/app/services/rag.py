"""Hybrid RAG retrieval pipeline — Query rewriting + ChromaDB + BM25 + RRF + BERT reranker."""

import asyncio
from functools import lru_cache
import re

from langchain_core.messages import HumanMessage
from rank_bm25 import BM25Okapi
from sentence_transformers import CrossEncoder

from app.config import settings
from app.services.llm_factory import get_fast_llm
from app.services.metrics_tracker import extract_token_usage, record_tokens
from app.services.vector_store import vector_store

_REWRITE_PROMPT = (
    "Generate {n} concise search queries to answer this question from a client RFP.\n"
    "Return one query per line, no numbering or bullets.\n"
    "Question: {query}"
)


@lru_cache(maxsize=1)
def _get_reranker() -> CrossEncoder:
    """Load the local BERT cross-encoder once per process (~500 MB)."""
    return CrossEncoder("cross-encoder/ms-marco-MiniLM-L-6-v2")


async def rewrite_queries(
    query: str,
    n: int = 3,
    bid_project_id: int | None = None,
) -> list[str]:
    """Expand a user question into [original_query, sub_query_1, sub_query_2, ...]."""
    if n <= 1:
        return [query]

    llm = get_fast_llm()
    response = await llm.ainvoke([
        HumanMessage(content=_REWRITE_PROMPT.format(n=n - 1, query=query))
    ])

    if bid_project_id is not None:
        inp, out = extract_token_usage(response)
        if inp or out:
            record_tokens(bid_project_id, "phase_2", settings.fast_llm_model, inp, out)

    content = response.content if isinstance(response.content, str) else str(response.content)
    lines = [line.strip() for line in content.strip().splitlines() if line.strip()]
    return [query] + lines[: n - 1]


_TOKEN_RE = re.compile(r"\w+(?:[-./]\w+)*")


def _tokenize(text: str) -> list[str]:
    """Tokenize preserving hyphenated/dotted IDs like 'AES-256', 'REQ-4.2.1', 'S/4HANA'."""
    return _TOKEN_RE.findall(text.lower())


def _rrf_score(rank: int, k: int = 60) -> float:
    """Reciprocal Rank Fusion score for a 0-indexed rank."""
    return 1.0 / (k + rank)


class _BM25Entry:
    __slots__ = ("count", "bm25", "doc_texts", "doc_metadatas")

    def __init__(
        self, count: int, bm25: BM25Okapi, doc_texts: list, doc_metadatas: list
    ) -> None:
        self.count = count
        self.bm25 = bm25
        self.doc_texts = doc_texts
        self.doc_metadatas = doc_metadatas


_bm25_cache: dict[str, _BM25Entry] = {}


def invalidate_bm25(bid_project_id: str) -> None:
    """Drop cached BM25 index when documents are re-ingested or deleted."""
    _bm25_cache.pop(str(bid_project_id), None)


def _get_bm25(bid_project_id: str) -> _BM25Entry | None:
    """Return cached BM25 index for a bid project, rebuilding only if chunk count changed."""
    pid = str(bid_project_id)
    count = vector_store.count(pid)
    if count == 0:
        _bm25_cache.pop(pid, None)
        return None

    cached = _bm25_cache.get(pid)
    if cached is not None and cached.count == count:
        return cached

    all_docs = vector_store.get_all(pid)
    doc_texts = all_docs["documents"] or []
    doc_metadatas = all_docs["metadatas"] or []
    if not doc_texts:
        _bm25_cache.pop(pid, None)
        return None

    tokenized = [_tokenize(t) for t in doc_texts]
    entry = _BM25Entry(count, BM25Okapi(tokenized), doc_texts, doc_metadatas)
    _bm25_cache[pid] = entry
    return entry


def _retrieve_hybrid_sync(
    bid_project_id: str,
    queries: list[str],
    top_k: int = 20,
) -> list[dict]:
    """Fuse dense (ChromaDB) and sparse (BM25) retrieval via RRF."""
    entry = _get_bm25(bid_project_id)
    if entry is None or not queries:
        return []

    bm25 = entry.bm25
    doc_texts = entry.doc_texts
    doc_metadatas = entry.doc_metadatas
    n_res = min(top_k, len(doc_texts))

    # Batch all sub-queries into 1 Chroma/OpenAI embedding call instead of N sequential calls
    dense_results = vector_store.query(bid_project_id, queries, n_results=n_res)
    dense_docs_all = dense_results.get("documents") or []
    dense_metas_all = dense_results.get("metadatas") or []

    rrf_scores: dict[str, float] = {}
    chunk_map: dict[str, dict] = {}

    for q_idx, query in enumerate(queries):
        # 1. Dense scores for this sub-query
        if q_idx < len(dense_docs_all):
            for rank, (doc, meta) in enumerate(zip(dense_docs_all[q_idx], dense_metas_all[q_idx])):
                cid = f"{meta.get('bid_project_id')}_{meta.get('chunk_index')}"
                rrf_scores[cid] = rrf_scores.get(cid, 0.0) + _rrf_score(rank)
                chunk_map.setdefault(cid, {"text": doc, **meta})

        # 2. Sparse BM25 scores for this sub-query
        scores = bm25.get_scores(_tokenize(query))
        sorted_idx = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)
        for rank, idx in enumerate(sorted_idx[:top_k]):
            if scores[idx] <= 0:
                break
            meta = doc_metadatas[idx]
            cid = f"{meta.get('bid_project_id')}_{meta.get('chunk_index')}"
            rrf_scores[cid] = rrf_scores.get(cid, 0.0) + _rrf_score(rank)
            chunk_map.setdefault(cid, {"text": doc_texts[idx], **meta})

    top = sorted(rrf_scores.items(), key=lambda x: x[1], reverse=True)[:top_k]
    return [chunk_map[cid] for cid, _ in top]


async def retrieve_hybrid(
    bid_project_id: str,
    queries: list[str],
    top_k: int = 20,
) -> list[dict]:
    """Run hybrid RRF retrieval off FastAPI's async event loop."""
    return await asyncio.to_thread(_retrieve_hybrid_sync, bid_project_id, queries, top_k)


def _diversify_by_section(chunks: list[dict], max_per_section: int = 3) -> list[dict]:
    """Cap per-section chunks so one long section cannot monopolize reranker slots."""
    section_counts: dict[str, int] = {}
    result: list[dict] = []
    for chunk in chunks:
        section = chunk.get("section_hint") or "_unknown"
        count = section_counts.get(section, 0)
        if count < max_per_section:
            result.append(chunk)
            section_counts[section] = count + 1
    return result


def _rerank_sync(
    queries: str | list[str],
    chunks: list[dict],
    top_n: int = 4,
) -> tuple[list[dict], list[float]]:
    """Score (sub_query, chunk) pairs with local BERT cross-encoder; keep max score per chunk."""
    if not chunks:
        return [], []
    query_list = [queries] if isinstance(queries, str) else [q for q in queries if q.strip()]
    if not query_list:
        return [], []

    reranker = _get_reranker()
    pairs: list[tuple[str, str]] = [
        (q, c["text"]) for c in chunks for q in query_list
    ]
    raw_scores = reranker.predict(pairs)  # type: ignore[arg-type]

    # Collapse (n_chunks * n_queries) scores into max logit per chunk
    n_q = len(query_list)
    chunk_scores: list[float] = []
    for i in range(len(chunks)):
        chunk_slice = raw_scores[i * n_q : (i + 1) * n_q]
        chunk_scores.append(float(max(chunk_slice)))

    ranked = sorted(zip(chunk_scores, chunks), key=lambda x: x[0], reverse=True)
    return [c for _, c in ranked[:top_n]], chunk_scores


async def rerank(
    queries: str | list[str],
    chunks: list[dict],
    top_n: int = 4,
) -> tuple[list[dict], list[float]]:
    """Run CPU-bound BERT cross-encoder inference off FastAPI's async event loop."""
    return await asyncio.to_thread(_rerank_sync, queries, chunks, top_n)


async def retrieve(
    bid_project_id: str,
    query: str,
    top_k: int | None = None,
    top_n: int | None = None,
) -> tuple[list[dict], list[float], int]:
    """Full Hybrid RAG funnel: query rewrite -> RRF hybrid -> diversify -> BERT rerank."""
    if not query.strip():
        return [], [], 0

    top_k = top_k or settings.top_k_retrieval
    top_n = top_n or settings.top_n_rerank
    pid_int = int(bid_project_id) if str(bid_project_id).isdigit() else None

    queries = await rewrite_queries(
        query, n=settings.query_rewrite_count, bid_project_id=pid_int
    )
    candidates = await retrieve_hybrid(bid_project_id, queries, top_k=top_k)
    candidates = _diversify_by_section(candidates, max_per_section=max(2, top_n - 1))
    chunks, scores = await rerank(queries, candidates, top_n=top_n)
    return chunks, scores, len(candidates)
