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
    prompt = (
        "You are a Solutions Architect. Call `get_approved_architectures` to inspect our "
        "company-approved technologies, then recommend the best 4-layer stack "
        "(frontend, backend, database, infra) with a concise rationale for these deliverables:\n\n"
        f"{deliverables}"
    )

    agent_result = await agent.ainvoke({"messages": [HumanMessage(content=prompt)]})
    _record_agent_tokens(bid_id, "phase_4", agent_result)

    structured: _ArchitectureOut = agent_result["structured_response"]
    arch = structured.model_dump()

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
