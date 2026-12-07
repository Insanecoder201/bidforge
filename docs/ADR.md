# BidForge Architecture Decision Records (ADRs)

## ADR-001: 100% Local PII / NDA Scrubbing (Zero Cloud LLM Leakage)
**Context:** Sending unredacted NER candidates to an external LLM to filter false positives violates strict enterprise confidentiality and NDA boundaries.
**Decision:** Use **Microsoft Presidio** (`presidio-analyzer`) + `phonenumbers` (E.164 international phone parsing) + deterministic key-value context rules locally on the host. Encrypt raw spans at rest with Fernet (`PII_ENCRYPTION_KEY`). Zero unredacted text leaves the server.

## ADR-002: Two Separate SQLite Databases (WAL Mode)
**Context:** We have 2 things to store which is the models and the checkpointing. Mixing them in one db results in cross concern. 
**Decision:** Keep `app.db` (relational business data via SQLAlchemy + Alembic) separate from `bid_state.db` (LangGraph `AsyncSqliteSaver` binary `msgpack` checkpoints). Both run in WAL mode (`PRAGMA journal_mode=WAL`) so concurrent reads never block writes.

## ADR-003: ChromaDB PersistentClient & Locked Embedding Contract
**Context:**  Larger dimensions often support more consistent internal representations, especially on complex tasks or specialized domains which supports our case. But obviously they do not increase the accuracy. 
**Decision:** Always use `chromadb.PersistentClient(path=CHROMA_PERSIST_PATH)` with `text-embedding-3-small` (1536 dims, cosine distance). Never change embedding dimensions post-ingestion.

## ADR-004: Hybrid RAG + Local BERT Cross-Encoder
**Context:** Using plain RAG, does not yield good results, as cosine similarity is not very good for exact matches. A sparse search is mandatory here to search with exact matches. 
**Decision:** Fuse dense ChromaDB cosine results and sparse BM25 (`rank-bm25`) results via Reciprocal Rank Fusion ($k=60$), diversify per section, then rerank locally with `cross-encoder/ms-marco-MiniLM-L-6-v2` (top-20 -> top-4).

## ADR-005: Deterministic Bid Calibration
**Context:** To calculate an accurate bid, rather than performing on assumptions, historical data reference is used to do that. 
**Decision:** Historical "Bid vs. Actual Delivered" outcomes are aggregated deterministically in Python (`calibration.py`), clamped to `[0.5, 2.0]` with `MIN_SAMPLES=3`, rather than letting an LLM perform arithmetic.

## ADR-006: Modular Domain Routers & Exact Token Telemetry
**Context:** To keep the endpoints modular and separated
**Decision:** Split FastAPI endpoints into focused domain routers (`bids.py`, `documents.py`, `chat.py`, `workflow.py`, `sync.py`, `metrics.py`) and record exact token usage rather than `len // 4` estimates.
