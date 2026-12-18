"""Modular router for Observability & Metrics Dashboard (/api/v1/bids/{id}/metrics)."""

import math

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models.observability import (
    ErrorLog,
    GuardrailLog,
    LatencyLog,
    Metric,
    QualityLog,
    RetrievalLog,
)
from app.routers.bids import get_bid_or_404
from app.services.calibration import accuracy_summary

router = APIRouter(tags=["Observability & Metrics"])


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, max(0, math.ceil(pct * len(sorted_vals)) - 1))
    return round(sorted_vals[idx], 2)


@router.get("/bids/{bid_id}/metrics")
def get_bid_metrics(bid_id: int, db: Session = Depends(get_db)) -> dict:
    """Return token/cost, P50/P95 latency, retrieval, quality, calibration, and guardrail telemetry."""
    get_bid_or_404(bid_id, db)

    # 1. Token Usage & Cost
    metric_rows = db.query(Metric).filter(Metric.bid_project_id == bid_id).all()
    by_phase: dict[str, dict] = {}
    total_inp = 0
    total_out = 0
    total_cost = 0.0
    has_estimated = False

    for m in metric_rows:
        total_inp += m.input_tokens
        total_out += m.output_tokens
        total_cost += m.cost_usd
        if m.is_estimated:
            has_estimated = True
        bucket = by_phase.setdefault(
            m.phase, {"phase": m.phase, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0}
        )
        bucket["input_tokens"] += m.input_tokens
        bucket["output_tokens"] += m.output_tokens
        bucket["cost_usd"] = round(bucket["cost_usd"] + m.cost_usd, 6)

    # 2. P50 / P95 Latency by Node
    lat_rows = db.query(LatencyLog).filter(LatencyLog.bid_project_id == bid_id).all()
    by_node: dict[str, list[float]] = {}
    for lat in lat_rows:
        by_node.setdefault(lat.node_name, []).append(lat.duration_ms)

    latency_summary = [
        {
            "node": node,
            "count": len(vals),
            "p50_ms": _percentile(sorted(vals), 0.50),
            "p95_ms": _percentile(sorted(vals), 0.95),
        }
        for node, vals in by_node.items()
    ]

    # 3. Hybrid RAG Retrieval Telemetry
    ret_rows = (
        db.query(RetrievalLog)
        .filter(RetrievalLog.bid_project_id == bid_id)
        .order_by(RetrievalLog.created_at.asc())
        .all()
    )

    # 4. Quality & Guardrails
    qual_rows = db.query(QualityLog).filter(QualityLog.bid_project_id == bid_id).all()
    err_rows = (
        db.query(ErrorLog)
        .filter(ErrorLog.bid_project_id == bid_id)
        .order_by(ErrorLog.created_at.desc())
        .limit(20)
        .all()
    )
    guard_rows = (
        db.query(GuardrailLog)
        .filter(GuardrailLog.bid_project_id == bid_id)
        .order_by(GuardrailLog.created_at.desc())
        .limit(50)
        .all()
    )

    return {
        "token_usage": {
            "total_input_tokens": total_inp,
            "total_output_tokens": total_out,
            "total_tokens": total_inp + total_out,
            "total_cost_usd": round(total_cost, 6),
            "budget_ceiling_usd": settings.max_cost_per_workflow_usd,
            "has_estimated_tokens": has_estimated,
            "by_phase": list(by_phase.values()),
        },
        "latency": {"by_node": latency_summary},
        "retrieval": {
            "queries": [
                {
                    "phase": r.phase,
                    "n_retrieved": r.n_retrieved,
                    "n_reranked": r.n_reranked,
                    "top_score": r.top_score,
                    "avg_score": r.avg_score,
                }
                for r in ret_rows
            ]
        },
        "quality": {
            "groundedness": [
                {"score": q.score, "reasoning": q.reasoning}
                for q in qual_rows
            ],
            "calibration": accuracy_summary(db, bid_id),
        },
        "errors_and_guardrails": {
            "errors": [
                {
                    "phase": e.phase,
                    "error_type": e.error_type,
                    "message": e.message,
                    "retries": e.retries,
                    "created_at": str(e.created_at),
                }
                for e in err_rows
            ],
            "guardrails": [
                {
                    "layer": g.layer,
                    "trigger": g.trigger,
                    "score": g.score,
                    "detail": g.detail,
                    "created_at": str(g.created_at),
                }
                for g in guard_rows
            ],
        },
    }
