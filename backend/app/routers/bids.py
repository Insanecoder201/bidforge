"""Modular router for BidProject CRUD lifecycle (/api/v1/bids)."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.bid import BidProject
from app.models.enums import BidPhase, BidStatus
from app.schemas.bid import BidCreate, BidSummary, phase_to_int

router = APIRouter(tags=["Bids"])


def get_bid_or_404(bid_id: int, db: Session) -> BidProject:
    """Reusable helper to fetch a BidProject or raise HTTP 404."""
    bid = db.query(BidProject).filter(BidProject.id == bid_id).first()
    if bid is None:
        raise HTTPException(status_code=404, detail=f"Bid project {bid_id} not found")
    return bid


def _to_bid_summary(bid: BidProject) -> BidSummary:
    docs = sorted(bid.documents, key=lambda d: d.upload_ts) if bid.documents else []
    latest_filename = docs[-1].filename if docs else None
    return BidSummary(
        id=bid.id,
        name=bid.name,
        client_name=bid.client_name,
        domain=bid.domain,
        phase=bid.phase.value,
        current_phase=phase_to_int(bid.phase.value),
        status=bid.status.value,
        created_at=str(bid.created_at),
        updated_at=str(bid.updated_at),
        document_filename=latest_filename,
    )


@router.post("/bids", response_model=BidSummary, status_code=201)
def create_bid(body: BidCreate, db: Session = Depends(get_db)) -> BidSummary:
    """Create a new RFP bid project starting in Phase 1 (redaction)."""
    bid = BidProject(
        name=body.name,
        client_name=body.client_name,
        domain=body.domain,
        phase=BidPhase.redaction,
        status=BidStatus.draft,
    )
    db.add(bid)
    db.commit()
    db.refresh(bid)
    return _to_bid_summary(bid)


@router.get("/bids", response_model=list[BidSummary])
def list_bids(db: Session = Depends(get_db)) -> list[BidSummary]:
    """List all non-archived bid projects ordered newest first."""
    bids = (
        db.query(BidProject)
        .filter(BidProject.status != BidStatus.archived)
        .order_by(BidProject.created_at.desc())
        .all()
    )
    return [_to_bid_summary(b) for b in bids]


@router.get("/bids/{bid_id}", response_model=BidSummary)
def get_bid(bid_id: int, db: Session = Depends(get_db)) -> BidSummary:
    """Fetch a single bid project by ID."""
    bid = get_bid_or_404(bid_id, db)
    return _to_bid_summary(bid)
