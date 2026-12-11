"""Document ingestion pipeline (Phase 1a: detect & stage PII -> Phase 1b: redact, chunk & embed).

Improvements over Acuity:
  - Fixes Acuity's multi-page duplication bug (preserves per-page text boundaries
    so page_number citations stay accurate).
  - Uses stored start_offset/end_offset for deterministic redaction (no str.find()).
  - Zero cloud LLM calls on unredacted PII.
"""

import os
from pathlib import Path

from sqlalchemy.orm import Session

from app.config import settings
from app.models.bid import BidProject, RFPDocument
from app.models.enums import BidPhase, DocumentStatus
from app.models.pii import PIIDetection, PIIIngestionLog
from app.services.chunker import chunk_document
from app.services.embedder import embed_and_store
from app.services.parser import ParsedDocument, parse_document
from app.services.pii_detection import (
    PIISpan,
    apply_redactions,
    decrypt_original,
    detect_pii_async,
    encrypt_original,
)
from app.services.vector_store import vector_store


async def _chunk_and_embed(
    document_id: int,
    bid_project_id: int,
    parsed: ParsedDocument,
    db: Session,
    *,
    redacted_pages: list[str] | None = None,
) -> int:
    """Chunk anonymized pages, embed into ChromaDB, and mark document ready."""
    anonymized_path: str | None = None
    if redacted_pages is not None:
        for page, r_text in zip(parsed.pages, redacted_pages):
            page.text = r_text

        os.makedirs("documents", exist_ok=True)
        anonymized_path = f"documents/{bid_project_id}_{document_id}_redacted.txt"
        Path(anonymized_path).write_text("\n\n".join(redacted_pages), encoding="utf-8")

    chunks = await chunk_document(
        parsed,
        str(bid_project_id),
        min_tokens=settings.chunk_size_min_tokens,
        max_tokens=settings.chunk_size_max_tokens,
    )

    stored = await embed_and_store(chunks)

    doc_update: dict = {"status": DocumentStatus.ready}
    if anonymized_path is not None:
        doc_update["anonymized_path"] = anonymized_path

    db.query(RFPDocument).filter(RFPDocument.id == document_id).update(doc_update)
    db.query(BidProject).filter(BidProject.id == bid_project_id).update(
        {"phase": BidPhase.chat}
    )
    db.commit()
    return stored


async def detect_and_stage_pii(
    document_id: int,
    bid_project_id: int,
    file_path: str,
    db: Session,
) -> int:
    """Phase 1a: Parse RFP, detect PII locally, encrypt spans, and stage for review."""
    bid_key = str(bid_project_id)

    # Reuse ChromaDB cache only if SQLite confirms ingestion finished cleanly
    if vector_store.exists(bid_key):
        doc = db.query(RFPDocument).filter(RFPDocument.id == document_id).first()
        if doc and doc.status == DocumentStatus.ready:
            return vector_store.count(bid_key)
        vector_store.delete(bid_key)

    existing_count = (
        db.query(PIIDetection)
        .filter(PIIDetection.document_id == document_id)
        .count()
    )
    if existing_count > 0:
        return existing_count

    parsed = await parse_document(file_path)

    if not settings.pii_detection_enabled:
        await _chunk_and_embed(document_id, bid_project_id, parsed, db)
        return 0

    # Form-feed (\f) preserves exact page boundaries when splitting redacted text back
    full_text = "\f".join(page.text for page in parsed.pages)
    spans = await detect_pii_async(full_text)

    for span in spans:
        db.add(
            PIIDetection(
                document_id=document_id,
                text_original=encrypt_original(span.text),
                text_replacement=span.replacement,
                pii_type=span.pii_type,
                detection_method=span.method,
                confidence=span.confidence,
                start_offset=span.start,
                end_offset=span.end,
                confirmed=False,
                overridden=False,
            )
        )

    db.add(
        PIIIngestionLog(
            bid_project_id=bid_project_id,
            document_id=document_id,
            event="pii_detected",
            detail=f"{len(spans)} PII/NDA span(s) detected locally (Presidio + rules)",
        )
    )
    db.query(RFPDocument).filter(RFPDocument.id == document_id).update(
        {"status": DocumentStatus.anonymising}
    )
    db.commit()

    if not settings.pii_review_gate:
        await complete_ingestion(document_id, bid_project_id, db)

    return len(spans)


async def complete_ingestion(
    document_id: int,
    bid_project_id: int,
    db: Session,
) -> int:
    """Phase 1b: Apply confirmed redactions via exact offsets, chunk, and embed."""
    doc = db.query(RFPDocument).filter(RFPDocument.id == document_id).first()
    if doc is None:
        raise ValueError(f"RFPDocument {document_id} not found")

    file_path = f"documents/{doc.bid_project_id}_{doc.filename}"
    parsed = await parse_document(file_path)
    full_text = "\f".join(page.text for page in parsed.pages)

    detections = (
        db.query(PIIDetection)
        .filter(
            PIIDetection.document_id == document_id,
            PIIDetection.overridden.is_(False),
        )
        .all()
    )

    spans_to_apply = [
        PIISpan(
            text=decrypt_original(det.text_original),
            replacement=det.text_replacement,
            pii_type=det.pii_type,
            method=det.detection_method,
            confidence=det.confidence,
            start=det.start_offset,
            end=det.end_offset,
        )
        for det in detections
    ]

    redacted_full = (
        apply_redactions(full_text, spans_to_apply) if spans_to_apply else full_text
    )
    redacted_pages = redacted_full.split("\f")
    if len(redacted_pages) != len(parsed.pages):
        redacted_pages = [redacted_full]

    db.add(
        PIIIngestionLog(
            bid_project_id=bid_project_id,
            document_id=document_id,
            event="redaction_completed",
            detail=f"{len(spans_to_apply)} PII/NDA span(s) redacted before vector indexing",
        )
    )
    db.commit()

    return await _chunk_and_embed(
        document_id,
        bid_project_id,
        parsed,
        db,
        redacted_pages=redacted_pages,
    )
