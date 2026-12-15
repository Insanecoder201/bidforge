"""Modular router for Phase 2b: 10-section Bid Response generation & DOCX export."""

import json
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.bid import BidResponse
from app.routers.bids import get_bid_or_404
from app.schemas.bid_response import TEMPLATE_VERSION, BidResponseOut, BidSectionOut
from app.services.bid_generator import generate_bid_response
from app.services.metrics_tracker import enforce_cost_budget

router = APIRouter(tags=["Phase 2b: Bid Response"])


def _to_response_out(row: BidResponse) -> BidResponseOut:
    raw_sections = json.loads(row.sections_json or "[]")
    sections = [BidSectionOut(**s) for s in raw_sections]
    return BidResponseOut(
        id=row.id,
        bid_project_id=row.bid_project_id,
        document_id=row.document_id,
        template_version=row.template_version or TEMPLATE_VERSION,
        download_url=f"/api/v1/bids/{row.bid_project_id}/export/response",
        created_at=str(row.created_at),
        sections=sections,
    )


@router.post("/bids/{bid_id}/response", response_model=BidResponseOut, status_code=201)
async def create_bid_response(
    bid_id: int,
    db: Session = Depends(get_db),
) -> BidResponseOut:
    """Generate the 10-section Bid Response (9 parallel LLM + 1 zero-LLM) and DOCX."""
    get_bid_or_404(bid_id, db)
    enforce_cost_budget(bid_id)
    try:
        row = await generate_bid_response(bid_id, db)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _to_response_out(row)


def _latest_response(bid_id: int, db: Session) -> BidResponse:
    row = (
        db.query(BidResponse)
        .filter(BidResponse.bid_project_id == bid_id)
        .order_by(BidResponse.created_at.desc(), BidResponse.id.desc())
        .first()
    )
    if row is None:
        raise HTTPException(
            status_code=404,
            detail="No bid response generated yet. Call POST /response first.",
        )
    return row


@router.get("/bids/{bid_id}/response", response_model=BidResponseOut)
def get_bid_response(bid_id: int, db: Session = Depends(get_db)) -> BidResponseOut:
    """Retrieve the latest generated 10-section Bid Response for this bid."""
    get_bid_or_404(bid_id, db)
    row = _latest_response(bid_id, db)
    return _to_response_out(row)


@router.get("/bids/{bid_id}/export/response")
def export_bid_response(bid_id: int, db: Session = Depends(get_db)) -> FileResponse:
    """Download the generated Bid Response as a Microsoft Word (.docx) attachment."""
    get_bid_or_404(bid_id, db)
    row = _latest_response(bid_id, db)

    file_path = Path(row.content_path)
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="DOCX file not found on disk.")

    return FileResponse(
        path=str(file_path),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename=f"bid_response_{bid_id}.docx",
    )
