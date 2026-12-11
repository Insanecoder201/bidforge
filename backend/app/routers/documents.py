"""Modular router for RFP upload, local PII review, and anonymized preview."""

import os
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from app.config import settings
from app.database import SessionLocal, get_db
from app.models.bid import RFPDocument
from app.models.enums import DocumentStatus
from app.models.pii import PIIDetection
from app.routers.bids import get_bid_or_404
from app.schemas.document import (
    RedactionDecisionResponse,
    RedactionDecisionsUpdate,
    RedactionSummaryResponse,
    RFPDocumentResponse,
)
from app.services.ingestion import complete_ingestion, detect_and_stage_pii
from app.services.pii_detection import decrypt_original

router = APIRouter(tags=["Documents & PII"])

_ALLOWED_EXTENSIONS = {".pdf", ".docx", ".doc", ".txt", ".md"}


def _latest_document(bid_id: int, db: Session) -> RFPDocument | None:
    return (
        db.query(RFPDocument)
        .filter(RFPDocument.bid_project_id == bid_id)
        .order_by(RFPDocument.upload_ts.desc())
        .first()
    )


@router.post(
    "/bids/{bid_id}/documents",
    response_model=RFPDocumentResponse,
    status_code=201,
)
async def upload_rfp_document(
    bid_id: int,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> RFPDocumentResponse:
    """Upload an RFP document and trigger background local PII detection."""
    get_bid_or_404(bid_id, db)

    safe_name = Path(file.filename or "rfp.txt").name
    ext = Path(safe_name).suffix.lower()
    if ext not in _ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{ext}'. Allowed: {sorted(_ALLOWED_EXTENSIONS)}",
        )

    content = await file.read()
    max_bytes = settings.max_file_size_mb * 1024 * 1024
    if len(content) > max_bytes:
        raise HTTPException(
            status_code=400,
            detail=f"File exceeds max size of {settings.max_file_size_mb} MB",
        )

    os.makedirs("documents", exist_ok=True)
    file_path = f"documents/{bid_id}_{safe_name}"
    Path(file_path).write_bytes(content)

    doc = RFPDocument(
        bid_project_id=bid_id,
        filename=safe_name,
        status=DocumentStatus.uploaded,
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)

    doc_id = doc.id

    async def _run_phase_1a() -> None:
        # Background tasks run after the request closes, so open a dedicated session.
        bg_db = SessionLocal()
        try:
            await detect_and_stage_pii(doc_id, bid_id, file_path, bg_db)
        finally:
            bg_db.close()

    background_tasks.add_task(_run_phase_1a)

    return RFPDocumentResponse(
        id=doc.id,
        bid_project_id=doc.bid_project_id,
        filename=doc.filename,
        status=doc.status.value,
        upload_ts=str(doc.upload_ts),
    )


@router.get(
    "/bids/{bid_id}/redaction-decisions",
    response_model=list[RedactionDecisionResponse],
)
def get_redaction_decisions(
    bid_id: int,
    db: Session = Depends(get_db),
) -> list[RedactionDecisionResponse]:
    """List detected PII/NDA spans for Bid Manager review (decrypted in-memory)."""
    get_bid_or_404(bid_id, db)
    doc = _latest_document(bid_id, db)
    if doc is None:
        return []

    detections = (
        db.query(PIIDetection)
        .filter(PIIDetection.document_id == doc.id)
        .order_by(PIIDetection.start_offset.asc())
        .all()
    )
    return [
        RedactionDecisionResponse(
            id=d.id,
            text_original=decrypt_original(d.text_original),
            text_replacement=d.text_replacement,
            pii_type=d.pii_type,
            detection_method=d.detection_method,
            confidence=d.confidence,
            start_offset=d.start_offset,
            end_offset=d.end_offset,
            confirmed=d.confirmed,
            overridden=d.overridden,
        )
        for d in detections
    ]


@router.patch(
    "/bids/{bid_id}/redaction-decisions",
    response_model=RedactionSummaryResponse,
)
async def apply_redaction_decisions(
    bid_id: int,
    body: RedactionDecisionsUpdate,
    db: Session = Depends(get_db),
) -> RedactionSummaryResponse:
    """Apply Bid Manager redaction decisions, then chunk & embed into ChromaDB."""
    get_bid_or_404(bid_id, db)
    doc = _latest_document(bid_id, db)
    if doc is None:
        return RedactionSummaryResponse(applied=0, skipped=0, status="no_pending_document")

    decision_map = {item.detection_id: item.confirmed for item in body.decisions}
    detections = db.query(PIIDetection).filter(PIIDetection.document_id == doc.id).all()

    applied = 0
    skipped = 0
    for det in detections:
        if det.id in decision_map:
            confirmed = decision_map[det.id]
            det.confirmed = confirmed
            det.overridden = not confirmed
        if det.overridden:
            skipped += 1
        else:
            applied += 1

    db.commit()
    await complete_ingestion(doc.id, bid_id, db)
    return RedactionSummaryResponse(
        applied=applied,
        skipped=skipped,
        status="ingestion_complete",
    )


@router.get("/bids/{bid_id}/document/preview", response_class=PlainTextResponse)
def preview_anonymized_document(
    bid_id: int,
    db: Session = Depends(get_db),
) -> str:
    """Return the anonymized RFP text persisted after redaction."""
    get_bid_or_404(bid_id, db)
    doc = _latest_document(bid_id, db)
    if doc is None or not doc.anonymized_path or not Path(doc.anonymized_path).exists():
        raise HTTPException(
            status_code=404,
            detail="Anonymized document not ready yet. Complete redaction review first.",
        )
    return Path(doc.anonymized_path).read_text(encoding="utf-8")
