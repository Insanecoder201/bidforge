"""Modular router for Phases 3-7 (LangGraph state machine + GitHub MCP sync)."""

import asyncio
import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.enums import BidPhase
from app.models.reference import ApprovedArchitecture, Consultant, ConsultantSkill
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


class ArchitectureUpdate(BaseModel):
    frontend: list[str]
    backend: list[str]
    database: list[str]
    infra: list[str]
    rationale: str = ""


class StaffingUpdate(BaseModel):
    members: list[dict]
    rationale: str = ""


class EstimateUpdate(BaseModel):
    workstreams: list[dict]
    blended_hourly_rate_usd: float


@router.get("/bids/{bid_id}/workflow-state")
def get_workflow_state(bid_id: int, db: Session = Depends(get_db)) -> dict:
    """Restore saved Phases 3-6 state from app.db so navigation never loses progress."""
    bid = get_bid_or_404(bid_id, db)
    deliverables = json.loads(bid.deliverables_json) if bid.deliverables_json else []
    return {
        "phase": bid.phase.value,
        "deliverables": deliverables,
        "architecture": bid.architecture_json,
        "staffing": bid.staffing_json,
        "bid_estimates": bid.bid_estimates_json,
    }


@router.get("/architectures/approved")
def list_approved_architectures(db: Session = Depends(get_db)) -> dict[str, list[str]]:
    """Return company-approved technologies grouped by architecture layer."""
    rows = (
        db.query(ApprovedArchitecture)
        .filter(ApprovedArchitecture.approved.is_(True))
        .order_by(ApprovedArchitecture.name.asc())
        .all()
    )
    grouped: dict[str, list[str]] = {"frontend": [], "backend": [], "database": [], "infra": []}
    for r in rows:
        if r.category in grouped:
            grouped[r.category].append(r.name)
    return grouped


@router.patch("/bids/{bid_id}/architecture")
async def update_architecture(
    bid_id: int,
    body: ArchitectureUpdate,
    db: Session = Depends(get_db),
) -> dict:
    """Save Bid Manager edits to Reference Architecture (strictly validated against approved catalog)."""
    bid = get_bid_or_404(bid_id, db)

    approved_names = {
        r[0]
        for r in db.query(ApprovedArchitecture.name)
        .filter(ApprovedArchitecture.approved.is_(True))
        .all()
    }
    submitted = body.frontend + body.backend + body.database + body.infra
    unapproved = [t for t in submitted if t not in approved_names]
    if unapproved:
        raise HTTPException(
            status_code=400,
            detail=f"Unapproved technologies not in company catalog: {sorted(set(unapproved))}",
        )

    old_arch = bid.architecture_json or {}
    old_stacks = (
        old_arch.get("frontend", []),
        old_arch.get("backend", []),
        old_arch.get("database", []),
        old_arch.get("infra", []),
    )
    new_stacks = (body.frontend, body.backend, body.database, body.infra)

    rationale = body.rationale
    if new_stacks != old_stacks and rationale == old_arch.get("rationale", ""):
        try:
            from langchain_core.messages import HumanMessage
            from app.config import settings
            from app.services.llm_factory import get_fast_llm
            from app.services.metrics_tracker import extract_token_usage, record_tokens

            summary_prompt = (
                "Write a concise 2-sentence architectural rationale covering ONLY these selected "
                f"technologies: frontend={body.frontend}, backend={body.backend}, "
                f"database={body.database}, infra={body.infra}."
            )
            resp = await get_fast_llm().ainvoke([HumanMessage(content=summary_prompt)])
            inp, out = extract_token_usage(resp)
            if inp or out:
                record_tokens(bid_id, "phase_4", settings.fast_llm_model, inp, out)
            rationale = resp.content.strip() if isinstance(resp.content, str) else rationale
        except Exception:
            rationale = (
                f"Selected stack: frontend={body.frontend}, backend={body.backend}, "
                f"database={body.database}, infra={body.infra}."
            )

    arch = body.model_dump()
    arch["rationale"] = rationale
    bid.architecture_json = arch
    db.commit()

    from app.services.workflow import get_workflow

    wf = await get_workflow()
    await wf.aupdate_state(
        {"configurable": {"thread_id": str(bid_id)}},
        {"architecture": arch},
    )
    return arch


@router.get("/consultants")
def list_bench_consultants(db: Session = Depends(get_db)) -> list[dict]:
    """Return all internal consultants with skills, hourly rate, and effective availability."""
    from sqlalchemy.orm import selectinload

    rows = (
        db.query(Consultant)
        .options(selectinload(Consultant.skills).selectinload(ConsultantSkill.skill))
        .order_by(Consultant.name.asc())
        .all()
    )
    return [
        {
            "consultant_id": c.id,
            "name": c.name,
            "role": c.role,
            "hourly_rate_usd": c.hourly_rate_usd,
            "matched_skills": [cs.skill.name for cs in c.skills if cs.skill],
            "effective_availability_pct": max(0, c.availability_pct - c.active_projects_count * 15),
            "allocation_pct": 50,
            "github_handle": c.github_handle,
        }
        for c in rows
    ]


@router.patch("/bids/{bid_id}/staffing")
async def update_staffing(
    bid_id: int,
    body: StaffingUpdate,
    db: Session = Depends(get_db),
) -> dict:
    """Save Bid Manager edits to Bench Staffing in app.db + LangGraph."""
    bid = get_bid_or_404(bid_id, db)
    old_staffing = bid.staffing_json or {}
    old_ids = [m.get("consultant_id") for m in old_staffing.get("members", [])]
    new_ids = [m.get("consultant_id") for m in body.members]

    rationale = body.rationale
    if new_ids != old_ids and rationale == old_staffing.get("rationale", ""):
        try:
            from langchain_core.messages import HumanMessage
            from app.config import settings
            from app.services.llm_factory import get_fast_llm
            from app.services.metrics_tracker import extract_token_usage, record_tokens

            summary_prompt = (
                "Write a concise 2-sentence staffing rationale for this updated delivery team:\n"
                f"{[{'name': m.get('name'), 'role': m.get('role'), 'skills': m.get('matched_skills'), 'alloc': m.get('allocation_pct')} for m in body.members]}"
            )
            resp = await get_fast_llm().ainvoke([HumanMessage(content=summary_prompt)])
            inp, out = extract_token_usage(resp)
            if inp or out:
                record_tokens(bid_id, "phase_5", settings.fast_llm_model, inp, out)
            rationale = resp.content.strip() if isinstance(resp.content, str) else rationale
        except Exception:
            rationale = f"Updated delivery team ({len(body.members)} consultants selected)."

    staffing = {
        "members": body.members,
        "total": len(body.members),
        "rationale": rationale,
    }
    bid.staffing_json = staffing
    db.commit()

    from app.services.workflow import get_workflow

    wf = await get_workflow()
    await wf.aupdate_state(
        {"configurable": {"thread_id": str(bid_id)}},
        {"staffing": staffing},
    )
    return staffing


@router.patch("/bids/{bid_id}/estimate")
async def update_estimate(
    bid_id: int,
    body: EstimateUpdate,
    db: Session = Depends(get_db),
) -> dict:
    """Save Bid Manager hour adjustments & recalculate total_hours + estimated_bid_usd."""
    bid = get_bid_or_404(bid_id, db)
    existing = dict(bid.bid_estimates_json or {})
    total_hours = round(sum(float(w.get("calibrated_hours", 0)) for w in body.workstreams), 1)
    total_points = sum(int(w.get("story_points", 0)) for w in body.workstreams)

    updated = {
        **existing,
        "workstreams": body.workstreams,
        "total_hours": total_hours,
        "total_points": total_points,
        "blended_hourly_rate_usd": round(body.blended_hourly_rate_usd, 2),
        "estimated_bid_usd": round(total_hours * body.blended_hourly_rate_usd, 2),
    }
    bid.bid_estimates_json = updated
    db.commit()

    from app.services.workflow import get_workflow

    wf = await get_workflow()
    await wf.aupdate_state(
        {"configurable": {"thread_id": str(bid_id)}},
        {"bid_estimates": updated},
    )
    return updated
