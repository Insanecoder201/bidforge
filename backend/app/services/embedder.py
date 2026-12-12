"""Embeds anonymized RFP chunks into ChromaDB off the async event loop."""

import asyncio

from app.services.chunker import Chunk
from app.services.vector_store import vector_store


async def embed_and_store(chunks: list[Chunk]) -> int:
    """Upsert chunks into ChromaDB via VectorStoreAdapter and return stored count."""
    if not chunks:
        return 0

    bid_project_id = chunks[0].bid_project_id
    ids = [f"{c.bid_project_id}_{c.chunk_index}" for c in chunks]
    documents = [c.text for c in chunks]
    metadatas = [
        {
            "bid_project_id": c.bid_project_id,
            "chunk_index": c.chunk_index,
            "detected_type": c.detected_type,
            "page_number": c.page_number,
            "section_hint": c.section_hint,
            "token_count": c.token_count,
        }
        for c in chunks
    ]

    # Chroma's OpenAIEmbeddingFunction makes synchronous HTTP calls; offload to threadpool.
    await asyncio.to_thread(
        vector_store.upsert,
        bid_project_id,
        ids,
        documents,
        metadatas,
    )
    from app.services.rag import invalidate_bm25

    invalidate_bm25(bid_project_id)
    return len(chunks)
