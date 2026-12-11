"""Vector store abstraction and ChromaDB PersistentClient adapter (ADR-003).

Embedding contract (locked):
  - Model: text-embedding-3-small (OpenAI)
  - Dimensions: 1536
  - Distance: cosine
"""

from abc import ABC, abstractmethod
import os

import chromadb
from chromadb.utils.embedding_functions import OpenAIEmbeddingFunction

from app.config import settings


class VectorStoreAdapter(ABC):
    """Abstract interface so ChromaDB can be swapped for Qdrant/Pinecone later."""

    @abstractmethod
    def upsert(
        self,
        bid_project_id: str,
        ids: list[str],
        documents: list[str],
        metadatas: list[dict],
    ) -> None: ...

    @abstractmethod
    def query(
        self, bid_project_id: str, query_texts: list[str], n_results: int = 20
    ) -> dict: ...

    @abstractmethod
    def get_all(self, bid_project_id: str) -> dict: ...

    @abstractmethod
    def count(self, bid_project_id: str) -> int: ...

    @abstractmethod
    def exists(self, bid_project_id: str) -> bool: ...

    @abstractmethod
    def delete(self, bid_project_id: str) -> None: ...


class ChromaAdapter(VectorStoreAdapter):
    """ChromaDB PersistentClient implementation behind VectorStoreAdapter."""

    def __init__(self) -> None:
        self._client: chromadb.ClientAPI | None = None
        self._ef: OpenAIEmbeddingFunction | None = None

    def _get_client(self) -> chromadb.ClientAPI:
        if self._client is None:
            os.makedirs(settings.chroma_persist_path, exist_ok=True)
            self._client = chromadb.PersistentClient(path=settings.chroma_persist_path)
        return self._client

    def _get_embedding_fn(self) -> OpenAIEmbeddingFunction:
        if self._ef is None:
            self._ef = OpenAIEmbeddingFunction(
                api_key=settings.openai_api_key,
                model_name="text-embedding-3-small",
                dimensions=settings.embedding_dimensions,
            )
        return self._ef

    def _collection_name(self, bid_project_id: str) -> str:
        return f"bid_{bid_project_id}"

    def _collection(self, bid_project_id: str):
        return self._get_client().get_or_create_collection(
            name=self._collection_name(bid_project_id),
            metadata={"hnsw:space": "cosine"},
            embedding_function=self._get_embedding_fn(),
        )

    def upsert(
        self,
        bid_project_id: str,
        ids: list[str],
        documents: list[str],
        metadatas: list[dict],
    ) -> None:
        """Insert or update document chunks and their embeddings in ChromaDB."""
        if not ids:
            return
        self._collection(bid_project_id).upsert(
            ids=ids,
            documents=documents,
            metadatas=metadatas,
        )

    def query(
        self, bid_project_id: str, query_texts: list[str], n_results: int = 20
    ) -> dict:
        """Run dense cosine similarity search against a bid project's collection."""
        col = self._collection(bid_project_id)
        total = col.count()
        if total == 0 or not query_texts:
            return {"ids": [[]], "documents": [[]], "metadatas": [[]], "distances": [[]]}
        return col.query(
            query_texts=query_texts,
            n_results=min(n_results, total),
            include=["documents", "metadatas", "distances"],
        )

    def get_all(self, bid_project_id: str) -> dict:
        """Fetch all chunk texts and metadata for BM25 indexing and full-doc scans."""
        col = self._collection(bid_project_id)
        if col.count() == 0:
            return {"ids": [], "documents": [], "metadatas": []}
        return col.get(include=["documents", "metadatas"])


    def exists(self, bid_project_id: str) -> bool:
        """Check if a collection exists on disk without creating an empty one."""
        target = self._collection_name(bid_project_id)
        return any(c.name == target for c in self._get_client().list_collections())

    def count(self, bid_project_id: str) -> int:
        """Return number of indexed chunks for a bid project (0 if absent)."""
        if not self.exists(bid_project_id):
            return 0
        return self._collection(bid_project_id).count()

    def delete(self, bid_project_id: str) -> None:
        """Delete a bid project's vector collection (no-op if already absent)."""
        if not self.exists(bid_project_id):
            return
        self._get_client().delete_collection(name=self._collection_name(bid_project_id))


vector_store = ChromaAdapter()
