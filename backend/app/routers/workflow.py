"""Modular router for Phases 3-7 (LangGraph state machine + GitHub MCP sync)."""

import asyncio
import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.enums import BidPhase
from app.models.wbs import WorkBreakdownEpic
from app.routers.bids import get_bid_or_404
from app.services.github_pull import pull_bid_from_github
from app.services.github_sync import sync_bid_to_github
from app.services.workflow import run_phase

router = APIRouter(tags=["Phases 3-7: LangGraph & Sync"])


async def _run_or_409(bid_id: int, next_phase: BidPhase, db: Session) -> dict:
    """Advance LangGraph one phase, mapping phase-order violations to HTTP 409."""
    bid = get_bid_or_404(bid_id, db)
    try:
        state = await run_phase(bid_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    bid.phase = next_phase
    db.commit()
    return state


class DeliverablesUpdate(BaseModel):
    deliverables: list[dict]


@router.post("/bids/{bid_id}/deliverables")
async def extract_deliverables(bid_id: int, db: Session = Depends(get_db)) -> dict:
    """Phase 3: Extract discrete deliverables from the approved Bid Response."""
    state = await _run_or_409(bid_id, BidPhase.architecture, db)
    return {"deliverables": state.get("deliverables", [])}


@router.patch("/bids/{bid_id}/deliverables")
async def update_deliverables(
    bid_id: int,
    body: DeliverablesUpdate,
    db: Session = Depends(get_db),
) -> dict:
    """Allow Bid Manager to edit deliverables before advancing to Phase 4."""
    bid = get_bid_or_404(bid_id, db)
    bid.deliverables_json = json.dumps(body.deliverables)
    db.commit()

    from app.services.workflow import get_workflow

    wf = await get_workflow()
    await wf.aupdate_state(
        {"configurable": {"thread_id": str(bid_id)}},
        {"deliverables": body.deliverables},
    )
    return {"deliverables": body.deliverables}


@router.post("/bids/{bid_id}/architecture")
async def recommend_architecture(bid_id: int, db: Session = Depends(get_db)) -> dict:
    """Phase 4: ReAct agent recommends a vetted 4-layer reference architecture."""
    state = await _run_or_409(bid_id, BidPhase.staffing, db)
    return state.get("architecture", {})


@router.post("/bids/{bid_id}/staffing")
async def suggest_staffing(bid_id: int, db: Session = Depends(get_db)) -> dict:
    """Phase 5: ReAct agent matches bench consultants by skill & availability."""
    state = await _run_or_409(bid_id, BidPhase.estimation, db)
    return state.get("staffing", {})


@router.post("/bids/{bid_id}/estimate")
async def estimate_bid(bid_id: int, db: Session = Depends(get_db)) -> dict:
    """Phase 6: Calibrated effort & USD bid estimation."""
    state = await _run_or_409(bid_id, BidPhase.wbs_sync, db)
    return state.get("bid_estimates", {})


@router.post("/bids/{bid_id}/epics")
async def generate_epics(bid_id: int, db: Session = Depends(get_db)) -> dict:
    """Phase 7: Generate WBS Epics & Tasks ready for GitHub/Jira sync."""
    state = await _run_or_409(bid_id, BidPhase.complete, db)
    return {"epics": state.get("epics", [])}


class SyncRequest(BaseModel):
    repo: str | None = None


@router.get("/bids/{bid_id}/epics")
def list_epics(bid_id: int, db: Session = Depends(get_db)) -> list[dict]:
    """Retrieve persisted WBS Epics, Tasks, and external sync statuses."""
    get_bid_or_404(bid_id, db)
    epics = (
        db.query(WorkBreakdownEpic)
        .filter(WorkBreakdownEpic.bid_project_id == bid_id)
        .order_by(WorkBreakdownEpic.id.asc())
        .all()
    )
    return [
        {
            "id": e.id,
            "title": e.title,
            "description": e.description,
            "estimated_points": e.estimated_points,
            "actual_points": e.actual_points,
            "estimated_hours": e.estimated_hours,
            "actual_hours": e.actual_hours,
            "selected": e.selected,
            "sync_status": e.sync_status.value,
            "sync_error": e.sync_error,
            "tracker_ref": e.tracker_ref,
            "tracker_url": e.tracker_url,
            "remote_state": e.remote_state,
            "tasks": [
                {
                    "id": t.id,
                    "title": t.title,
                    "description": t.description,
                    "estimated_points": t.estimated_points,
                    "actual_points": t.actual_points,
                    "estimated_hours": t.estimated_hours,
                    "actual_hours": t.actual_hours,
                    "labels": t.labels,
                    "assignees": t.assignees,
                    "selected": t.selected,
                    "sync_status": t.sync_status.value,
                    "sync_error": t.sync_error,
                    "tracker_ref": t.tracker_ref,
                    "tracker_url": t.tracker_url,
                    "remote_state": t.remote_state,
                }
                for t in e.tasks
            ],
        }
        for e in epics
    ]


@router.post("/bids/{bid_id}/sync")
async def sync_to_github(
    bid_id: int,
    body: SyncRequest | None = None,
    db: Session = Depends(get_db),
) -> dict:
    """Push selected WBS Epics & Tasks to GitHub Milestones & Issues."""
    get_bid_or_404(bid_id, db)
    repo = body.repo if body else None
    try:
        return await asyncio.to_thread(sync_bid_to_github, bid_id, db, repo)
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/bids/{bid_id}/sync/pull")
async def pull_from_github(
    bid_id: int,
    body: SyncRequest | None = None,
    db: Session = Depends(get_db),
) -> dict:
    """Pull closed GitHub states & actuals back into SQLite and record calibration outcomes."""
    get_bid_or_404(bid_id, db)
    repo = body.repo if body else None
    try:
        return await asyncio.to_thread(pull_bid_from_github, bid_id, db, repo)
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
