"""LangGraph workflow — BidState, Phases 3-7 agent nodes, and AsyncSqliteSaver checkpointer."""

import asyncio
from functools import wraps
import logging
import os
import time
from typing import Any, TypedDict

from langchain_core.messages import HumanMessage
from langchain_core.tools import tool
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph import END, StateGraph
from langgraph.prebuilt import create_react_agent
from pydantic import BaseModel, Field

from app.config import settings
from app.database import SessionLocal
from app.models.bid import BidProject, BidResponse
from app.models.reference import ApprovedArchitecture, Consultant, ConsultantSkill, Skill
from app.services.calibration import get_calibration
from app.services.llm_factory import get_llm, invoke_structured
from app.services.metrics_tracker import (
    CostBudgetExceededError,
    enforce_cost_budget,
    extract_token_usage,
    record_error,
    record_latency,
    record_tokens,
)

logger = logging.getLogger(__name__)


class BidState(TypedDict):
    bid_project_id: str
    deliverables: list[dict]       # Phase 3
    architecture: dict             # Phase 4
    staffing: dict                 # Phase 5
    bid_estimates: dict            # Phase 6
    epics: list[dict]              # Phase 7
    phase_status: dict[str, str]   # {"phase_2": "complete", "phase_3": "in_progress", ...}


def _require_phase_complete(state: BidState, phase_num: int) -> None:
    """Enforce sequential phase ordering (callers map ValueError -> HTTP 409)."""
    if phase_num <= 2:
        return
    prev_key = f"phase_{phase_num - 1}"
    status = state.get("phase_status") or {}
    if status.get(prev_key) != "complete":
        raise ValueError(
            f"Phase {phase_num - 1} must be complete before starting phase {phase_num}. "
            f"Current status: {status.get(prev_key)!r}"
        )


def with_retry(max_retries: int = 3, base_delay: float = 1.0):
    """Node-level exponential backoff retry (never retries CostBudgetExceededError)."""
    def decorator(fn):
        @wraps(fn)
        async def wrapper(*args, **kwargs):
            for attempt in range(max_retries):
                try:
                    return await fn(*args, **kwargs)
                except CostBudgetExceededError:
                    raise
                except Exception as exc:
                    if attempt == max_retries - 1:
                        raise
                    logger.warning("Node %s attempt %d failed: %s", fn.__name__, attempt + 1, exc)
                    await asyncio.sleep(base_delay * (2 ** attempt))
        return wrapper
    return decorator


# ---------------------------------------------------------------------------
# Phase 4-5 LangGraph Tools (SQLite-grounded)
# ---------------------------------------------------------------------------


@tool
def get_approved_architectures(category: str | None = None) -> list[dict]:
    """Query enterprise-approved technologies from SQLite, optionally filtered by category."""
    with SessionLocal() as db:
        q = db.query(ApprovedArchitecture).filter(ApprovedArchitecture.approved.is_(True))
        if category:
            q = q.filter(ApprovedArchitecture.category == category.strip().lower())
        rows = q.all()
        return [
            {"name": r.name, "category": r.category, "rationale": r.rationale or ""}
            for r in rows
        ]


@tool
def get_consultants_for_skills(skills: list[str]) -> list[dict]:
    """Match internal consultants to required skills, sorted by match score and availability."""
    from sqlalchemy.orm import selectinload

    wanted = {s.strip().lower() for s in skills if s.strip()}
    with SessionLocal() as db:
        consultants = (
            db.query(Consultant)
            .options(selectinload(Consultant.skills).selectinload(ConsultantSkill.skill))
            .all()
        )
        results: list[dict] = []
        for c in consultants:
            c_skills = [cs.skill.name for cs in c.skills if cs.skill]
            matched = [sk for sk in c_skills if sk.lower() in wanted]
            if wanted and not matched:
                continue
            match_score = round(len(matched) / len(wanted), 2) if wanted else 1.0
            effective_avail = max(0, c.availability_pct - c.active_projects_count * 15)
            results.append(
                {
                    "consultant_id": c.id,
                    "name": c.name,
                    "role": c.role,
                    "hourly_rate_usd": c.hourly_rate_usd,
                    "matched_skills": matched,
                    "all_skills": c_skills,
                    "match_score": match_score,
                    "effective_availability_pct": effective_avail,
                    "active_projects_count": c.active_projects_count,
                    "github_handle": c.github_handle,
                }
            )

        results.sort(
            key=lambda x: (
                x["match_score"],
                x["effective_availability_pct"],
                -x["active_projects_count"],
            ),
            reverse=True,
        )
        return results[:10]


# ---------------------------------------------------------------------------
# Phase 3-7 LangGraph Nodes
# ---------------------------------------------------------------------------


class _DeliverableItem(BaseModel):
    id: str
    title: str
    label: str = Field(description="One of: frontend, backend, devops, QA, PM, design, data, infra")
    description: str


class _DeliverablesOut(BaseModel):
    deliverables: list[_DeliverableItem] = Field(min_length=1, max_length=20)


@with_retry()
async def _phase_3_deliverables_node(state: BidState) -> dict[str, Any]:
    """Phase 3: Extract structured deliverable workstreams from the approved Bid Response."""
    import json

    t0 = time.monotonic()
    bid_id = int(state["bid_project_id"])
    enforce_cost_budget(bid_id)

    with SessionLocal() as db:
        resp_row = (
            db.query(BidResponse)
            .filter(BidResponse.bid_project_id == bid_id)
            .order_by(BidResponse.created_at.desc(), BidResponse.id.desc())
            .first()
        )
        sections_text = ""
        if resp_row and resp_row.sections_json:
            sections = json.loads(resp_row.sections_json)
            sections_text = "\n\n".join(f"## {s['title']}\n{s['content']}" for s in sections)

    prompt = (
        "You are a Technical Bid Analyst. Extract all discrete deliverable workstreams "
        "from this Bid Response (with short UUIDs or slug IDs, concise titles, discipline labels, "
        "and 1-sentence descriptions).\n\n"
        f"{sections_text}"
    )

    parsed = await invoke_structured(
        get_llm(),
        _DeliverablesOut,
        [HumanMessage(content=prompt)],
        bid_project_id=bid_id,
        phase="phase_3",
        model_name=settings.main_llm_model,
    )
    deliverables = [d.model_dump() for d in parsed.deliverables]

    with SessionLocal() as db:
        db.query(BidProject).filter(BidProject.id == bid_id).update(
            {"deliverables_json": json.dumps(deliverables)}
        )
        db.commit()

    record_latency(bid_id, "phase_3", "deliverables_node", (time.monotonic() - t0) * 1000)
    ps = dict(state.get("phase_status") or {})
    ps["phase_3"] = "complete"
    return {"phase_status": ps, "deliverables": deliverables}


def _record_agent_tokens(bid_id: int, phase: str, agent_result: dict) -> None:
    """Sum exact token usage across all ReAct agent turns and persist to metrics."""
    inp_total, out_total = 0, 0
    for msg in agent_result.get("messages", []):
        m_inp, m_out = extract_token_usage(msg)
        inp_total += m_inp
        out_total += m_out
    if inp_total or out_total:
        record_tokens(bid_id, phase, settings.main_llm_model, inp_total, out_total)


class _ArchitectureOut(BaseModel):
    frontend: list[str]
    backend: list[str]
    database: list[str]
    infra: list[str]
    rationale: str


@with_retry()
async def _phase_4_architecture_node(state: BidState) -> dict[str, Any]:
    """Phase 4: ReAct agent recommending an approved 4-layer reference architecture."""
    _require_phase_complete(state, 4)
    t0 = time.monotonic()
    bid_id = int(state["bid_project_id"])
    enforce_cost_budget(bid_id)

    agent = create_react_agent(
        get_llm(),
        tools=[get_approved_architectures],
        response_format=_ArchitectureOut,
    )

    deliverables = state.get("deliverables") or []
    labels = {str(d.get("label", "")).strip().lower() for d in deliverables if d.get("label")}
    needs_frontend = not labels or bool(labels & {"frontend", "design"})
    needs_backend = not labels or bool(labels & {"backend", "data"})
    needs_infra = not labels or bool(labels & {"infra", "devops", "qa", "backend"})

    prompt = (
        "You are a Solutions Architect. Call `get_approved_architectures` to inspect our "
        "company-approved technologies, then recommend the best stack with a concise rationale "
        "for these deliverables.\n"
        f"Active deliverable labels: {sorted(labels)}.\n"
        "IMPORTANT: Only populate layers needed by those deliverable labels. "
        "Return an empty list [] for any unneeded layer (for example, if 'frontend'/'design' is "
        "absent, return frontend=[]).\n\n"
        f"Deliverables: {deliverables}"
    )

    agent_result = await agent.ainvoke({"messages": [HumanMessage(content=prompt)]})
    _record_agent_tokens(bid_id, "phase_4", agent_result)

    structured: _ArchitectureOut = agent_result["structured_response"]
    arch = structured.model_dump()
    if not needs_frontend:
        arch["frontend"] = []
    if not needs_backend:
        arch["backend"] = []
        arch["database"] = []
    if not needs_infra:
        arch["infra"] = []

    with SessionLocal() as db:
        db.query(BidProject).filter(BidProject.id == bid_id).update(
            {"architecture_json": arch}
        )
        db.commit()

    record_latency(bid_id, "phase_4", "architecture_node", (time.monotonic() - t0) * 1000)
    ps = dict(state.get("phase_status") or {})
    ps["phase_4"] = "complete"
    return {"phase_status": ps, "architecture": arch}


class _StaffMember(BaseModel):
    consultant_id: int
    name: str
    role: str
    hourly_rate_usd: float
    matched_skills: list[str]
    effective_availability_pct: int
    allocation_pct: int = Field(ge=10, le=100, default=50)
    github_handle: str | None = None


class _StaffingOut(BaseModel):
    members: list[_StaffMember] = Field(min_length=1, max_length=10)
    rationale: str


@with_retry()
async def _phase_5_staffing_node(state: BidState) -> dict[str, Any]:
    """Phase 5: ReAct agent matching bench consultants to the proposed architecture."""
    _require_phase_complete(state, 5)
    t0 = time.monotonic()
    bid_id = int(state["bid_project_id"])
    enforce_cost_budget(bid_id)

    agent = create_react_agent(
        get_llm(),
        tools=[get_consultants_for_skills],
        response_format=_StaffingOut,
    )

    arch = state.get("architecture") or {}
    deliverables = state.get("deliverables") or []
    prompt = (
        "You are a Resource Staffing Manager. Call `get_consultants_for_skills` using the "
        "skills implied by this architecture and deliverables, then select an optimal delivery "
        "team (balancing match score, effective availability, and hourly rate).\n\n"
        f"Architecture: {arch}\n\nDeliverables: {deliverables}"
    )

    agent_result = await agent.ainvoke({"messages": [HumanMessage(content=prompt)]})
    _record_agent_tokens(bid_id, "phase_5", agent_result)

    structured: _StaffingOut = agent_result["structured_response"]
    staffing = {
        "members": [m.model_dump() for m in structured.members],
        "total": len(structured.members),
        "rationale": structured.rationale,
    }

    with SessionLocal() as db:
        db.query(BidProject).filter(BidProject.id == bid_id).update(
            {"staffing_json": staffing}
        )
        db.commit()

    record_latency(bid_id, "phase_5", "staffing_node", (time.monotonic() - t0) * 1000)
    ps = dict(state.get("phase_status") or {})
    ps["phase_5"] = "complete"
    return {"phase_status": ps, "staffing": staffing}


class _WorkstreamEstimate(BaseModel):
    title: str
    category: str = Field(description="e.g. backend, frontend, infra, security, data")
    raw_hours: float = Field(gt=0)
    story_points: int = Field(ge=1, le=55)
    rationale: str


class _EstimationOut(BaseModel):
    workstreams: list[_WorkstreamEstimate] = Field(min_length=1, max_length=20)
    assumptions: list[str] = Field(default_factory=list)


@with_retry()
async def _phase_6_estimation_node(state: BidState) -> dict[str, Any]:
    """Phase 6: LLM effort estimation + deterministic calibration + USD bid pricing."""
    _require_phase_complete(state, 6)
    t0 = time.monotonic()
    bid_id = int(state["bid_project_id"])
    enforce_cost_budget(bid_id)

    deliverables = state.get("deliverables") or []
    arch = state.get("architecture") or {}
    staffing = state.get("staffing") or {}

    prompt = (
        "You are a Principal Delivery Estimator. Estimate effort in raw engineering hours and "
        "story points for each deliverable based on this architecture and team.\n\n"
        f"Deliverables: {deliverables}\n\n"
        f"Architecture: {arch}\n\n"
        f"Staffed Team: {staffing.get('members') or []}"
    )

    parsed = await invoke_structured(
        get_llm(),
        _EstimationOut,
        [HumanMessage(content=prompt)],
        bid_project_id=bid_id,
        phase="phase_6",
        model_name=settings.main_llm_model,
    )

    with SessionLocal() as db:
        bid = db.query(BidProject).filter(BidProject.id == bid_id).first()
        domain = bid.domain if bid else None
        cal = get_calibration(db, domain=domain, metric="hours")

    factor = cal["factor"]
    # Compute allocation-weighted blended hourly rate from Phase 5 staffed team
    members = staffing.get("members") or []
    total_alloc = sum(m.get("allocation_pct", 50) for m in members)
    if members and total_alloc > 0:
        blended_rate = sum(
            m.get("hourly_rate_usd", 150.0) * m.get("allocation_pct", 50)
            for m in members
        ) / total_alloc
    else:
        blended_rate = 150.0

    calibrated_items: list[dict] = []
    raw_total_hours = 0.0
    total_hours = 0.0
    total_points = 0

    for ws in parsed.workstreams:
        cal_hrs = round(ws.raw_hours * factor, 1)
        cal_pts = round(ws.story_points * factor)
        raw_total_hours += ws.raw_hours
        total_hours += cal_hrs
        total_points += cal_pts
        calibrated_items.append(
            {
                "title": ws.title,
                "category": ws.category,
                "raw_hours": round(ws.raw_hours, 1),
                "calibrated_hours": cal_hrs,
                "story_points": cal_pts,
                "confidence_low_hrs": round(cal_hrs * 0.85, 1),
                "confidence_high_hrs": round(cal_hrs * 1.20, 1),
                "rationale": ws.rationale,
            }
        )

    estimates = {
        "workstreams": calibrated_items,
        "raw_total_hours": round(raw_total_hours, 1),
        "total_hours": round(total_hours, 1),
        "total_points": total_points,
        "blended_hourly_rate_usd": round(blended_rate, 2),
        "estimated_bid_usd": round(total_hours * blended_rate, 2),
        "calibration_factor": factor,
        "calibration_samples": cal["samples"],
        "calibration_bucket": cal["bucket"],
        "assumptions": parsed.assumptions,
    }

    with SessionLocal() as db:
        db.query(BidProject).filter(BidProject.id == bid_id).update(
            {"bid_estimates_json": estimates}
        )
        db.commit()

    record_latency(bid_id, "phase_6", "estimation_node", (time.monotonic() - t0) * 1000)
    ps = dict(state.get("phase_status") or {})
    ps["phase_6"] = "complete"
    return {"phase_status": ps, "bid_estimates": estimates}


class _WBSTaskSchema(BaseModel):
    title: str
    description: str
    estimated_points: int = Field(ge=1, le=13, default=3)
    estimated_hours: float = Field(gt=0, default=8.0)
    labels: list[str] = Field(default_factory=list)
    assignees: list[str] = Field(default_factory=list)


class _WBSEpicSchema(BaseModel):
    title: str
    description: str
    tasks: list[_WBSTaskSchema] = Field(min_length=1, max_length=12)


class _WBSOutput(BaseModel):
    epics: list[_WBSEpicSchema] = Field(min_length=1, max_length=10)


@with_retry()
async def _phase_7_epics_node(state: BidState) -> dict[str, Any]:
    """Phase 7: Generate structured WBS Epics & Tasks and persist to wbs_epics/wbs_tasks."""
    from app.models.enums import BidPhase, SyncStatus
    from app.models.wbs import WorkBreakdownEpic, WorkBreakdownTask

    _require_phase_complete(state, 7)
    t0 = time.monotonic()
    bid_id = int(state["bid_project_id"])
    enforce_cost_budget(bid_id)

    deliverables = state.get("deliverables") or []
    estimates = state.get("bid_estimates") or {}
    staffing = state.get("staffing") or {}

    prompt = (
        "You are an Agile Delivery Lead. Break these deliverables and calibrated estimates "
        "into concrete WBS Epics and Tasks ready for GitHub Milestones & Issues.\n"
        "Assign tasks to matching team `github_handle`s where appropriate, include domain labels "
        "(e.g. 'backend', 'frontend', 'infra', 'security'), and keep task points in Fibonacci 1-13.\n\n"
        f"Deliverables: {deliverables}\n\n"
        f"Calibrated Estimates: {estimates.get('workstreams') or []}\n\n"
        f"Staffed Team: {staffing.get('members') or []}"
    )

    parsed = await invoke_structured(
        get_llm(),
        _WBSOutput,
        [HumanMessage(content=prompt)],
        bid_project_id=bid_id,
        phase="phase_7",
        model_name=settings.main_llm_model,
    )

    epics_out: list[dict] = []
    with SessionLocal() as db:
        # Clear prior generated WBS items cleanly (ORM delete triggers cascade on tasks)
        for old in db.query(WorkBreakdownEpic).filter(WorkBreakdownEpic.bid_project_id == bid_id).all():
            db.delete(old)
        db.flush()

        for ep in parsed.epics:
            ep_pts = sum(t.estimated_points for t in ep.tasks)
            ep_hrs = round(sum(t.estimated_hours for t in ep.tasks), 1)
            epic_row = WorkBreakdownEpic(
                bid_project_id=bid_id,
                title=ep.title,
                description=ep.description,
                estimated_points=ep_pts,
                estimated_hours=ep_hrs,
                sync_status=SyncStatus.pending,
            )
            db.add(epic_row)
            db.flush()

            task_dicts: list[dict] = []
            for t in ep.tasks:
                task_row = WorkBreakdownTask(
                    epic_id=epic_row.id,
                    title=t.title,
                    description=t.description,
                    estimated_points=t.estimated_points,
                    estimated_hours=t.estimated_hours,
                    labels=t.labels,
                    assignees=t.assignees,
                    sync_status=SyncStatus.pending,
                )
                db.add(task_row)
                db.flush()
                task_dicts.append(
                    {
                        "id": task_row.id,
                        "title": task_row.title,
                        "description": task_row.description,
                        "estimated_points": task_row.estimated_points,
                        "estimated_hours": task_row.estimated_hours,
                        "labels": task_row.labels,
                        "assignees": task_row.assignees,
                    }
                )

            epics_out.append(
                {
                    "id": epic_row.id,
                    "title": epic_row.title,
                    "description": epic_row.description,
                    "estimated_points": epic_row.estimated_points,
                    "estimated_hours": epic_row.estimated_hours,
                    "tasks": task_dicts,
                }
            )

        db.query(BidProject).filter(BidProject.id == bid_id).update({"phase": BidPhase.wbs_sync})
        db.commit()

    record_latency(bid_id, "phase_7", "epics_node", (time.monotonic() - t0) * 1000)
    ps = dict(state.get("phase_status") or {})
    ps["phase_7"] = "complete"
    return {"phase_status": ps, "epics": epics_out}


# ---------------------------------------------------------------------------
# Graph Assembly & AsyncSqliteSaver Checkpointer
# ---------------------------------------------------------------------------

_workflow_instance = None
_aiosqlite_conn = None


def _compile_graph(checkpointer):
    """Assemble Phases 3-7 into a human-in-the-loop LangGraph state machine."""
    workflow = StateGraph(BidState)

    workflow.add_node("phase_3_deliverables", _phase_3_deliverables_node)
    workflow.add_node("phase_4_architecture", _phase_4_architecture_node)
    workflow.add_node("phase_5_staffing",     _phase_5_staffing_node)
    workflow.add_node("phase_6_estimation",   _phase_6_estimation_node)
    workflow.add_node("phase_7_epics",        _phase_7_epics_node)

    workflow.set_entry_point("phase_3_deliverables")
    workflow.add_edge("phase_3_deliverables", "phase_4_architecture")
    workflow.add_edge("phase_4_architecture", "phase_5_staffing")
    workflow.add_edge("phase_5_staffing",     "phase_6_estimation")
    workflow.add_edge("phase_6_estimation",   "phase_7_epics")
    workflow.add_edge("phase_7_epics",        END)

    return workflow.compile(
        checkpointer=checkpointer,
        interrupt_after=[
            "phase_3_deliverables",
            "phase_4_architecture",
            "phase_5_staffing",
            "phase_6_estimation",
        ],
    )


async def get_workflow():
    """Return the compiled LangGraph singleton backed by AsyncSqliteSaver (WAL mode)."""
    global _workflow_instance, _aiosqlite_conn
    if _workflow_instance is None:
        import aiosqlite

        parent = os.path.dirname(os.path.abspath(settings.bid_state_db_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        _aiosqlite_conn = await aiosqlite.connect(settings.bid_state_db_path)
        await _aiosqlite_conn.execute("PRAGMA journal_mode=WAL")
        checkpointer = AsyncSqliteSaver(_aiosqlite_conn)
        _workflow_instance = _compile_graph(checkpointer)
    return _workflow_instance


async def run_phase(
    bid_project_id: int | str,
    state_update: dict | None = None,
) -> dict[str, Any]:
    """Run or resume the next LangGraph phase for a bid project.

    - First call: initializes BidState and runs Phase 3 (Deliverables).
    - Subsequent calls: resumes from the last `interrupt_after` checkpoint in bid_state.db.
    """
    wf = await get_workflow()
    pid_str = str(bid_project_id)
    config: dict = {"configurable": {"thread_id": pid_str}}

    existing = await wf.aget_state(config)
    existing_vals = existing.values or {}
    existing_ps = dict(existing_vals.get("phase_status") or {})

    # Phases 1-2 run prior to this graph; ensure their completion is recorded
    safe_ps = {"phase_1": "complete", "phase_2": "complete", **existing_ps}
    if state_update and "phase_status" in state_update:
        safe_ps.update(state_update["phase_status"])

    if existing_vals and existing.next:
        # Graph is paused at an interrupt_after gate — merge edits & resume in-place
        merged = dict(state_update or {})
        merged["phase_status"] = safe_ps
        await wf.aupdate_state(config, merged)
        return await wf.ainvoke(None, config=config)

    # Fresh start at Phase 3
    initial_state: BidState = {
        "bid_project_id": pid_str,
        "deliverables": [],
        "architecture": {},
        "staffing": {},
        "bid_estimates": {},
        "epics": [],
        "phase_status": safe_ps,
        **(state_update or {}),
    }
    initial_state["phase_status"] = safe_ps
    return await wf.ainvoke(initial_state, config=config)
