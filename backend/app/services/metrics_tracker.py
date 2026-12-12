"""Observability & cost-budget enforcement for BidForge workflows."""

from sqlalchemy import func

from app.config import settings
from app.database import SessionLocal
from app.models.observability import (
    ErrorLog,
    LatencyLog,
    Metric,
    QualityLog,
    RetrievalLog,
)

# Default per-1K token rates (USD)
_INPUT_RATE_PER_1K = 0.0015
_OUTPUT_RATE_PER_1K = 0.0020


class CostBudgetExceededError(Exception):
    """Raised when a bid project exceeds MAX_COST_PER_WORKFLOW_USD."""


def calc_cost(input_tokens: int, output_tokens: int) -> float:
    """Compute USD cost for a single LLM call."""
    return round(
        (input_tokens / 1000.0) * _INPUT_RATE_PER_1K
        + (output_tokens / 1000.0) * _OUTPUT_RATE_PER_1K,
        6,
    )


def enforce_cost_budget(bid_project_id: int) -> None:
    """Abort workflow with HTTP 402 if cumulative spend hits MAX_COST_PER_WORKFLOW_USD."""
    with SessionLocal() as db:
        total = (
            db.query(func.coalesce(func.sum(Metric.cost_usd), 0.0))
            .filter(Metric.bid_project_id == bid_project_id)
            .scalar()
        ) or 0.0

    if float(total) >= settings.max_cost_per_workflow_usd:
        raise CostBudgetExceededError(
            f"Bid project {bid_project_id} reached cost ceiling "
            f"(${float(total):.4f} >= ${settings.max_cost_per_workflow_usd:.2f})."
        )


def extract_token_usage(msg) -> tuple[int, int]:
    """Extract (input_tokens, output_tokens) from a LangChain message or stream chunk."""
    usage = getattr(msg, "usage_metadata", None)
    if isinstance(usage, dict):
        inp = int(usage.get("input_tokens") or 0)
        out = int(usage.get("output_tokens") or 0)
        if inp or out:
            return inp, out

    resp_meta = getattr(msg, "response_metadata", None)
    if isinstance(resp_meta, dict):
        tu = resp_meta.get("token_usage") or resp_meta.get("usage")
        if isinstance(tu, dict):
            inp = int(tu.get("prompt_tokens") or tu.get("input_tokens") or 0)
            out = int(tu.get("completion_tokens") or tu.get("output_tokens") or 0)
            return inp, out

    return 0, 0


def record_tokens(
    bid_project_id: int,
    phase: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    *,
    is_estimated: bool = False,
) -> float:
    """Persist token usage + calculated USD cost to metrics table. Returns cost_usd."""
    cost = calc_cost(input_tokens, output_tokens)
    if not settings.metrics_enabled:
        return cost
    with SessionLocal() as db:
        db.add(
            Metric(
                bid_project_id=bid_project_id,
                phase=phase,
                model=model,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cost_usd=cost,
                is_estimated=is_estimated,
            )
        )
        db.commit()
    return cost


def record_latency(
    bid_project_id: int,
    phase: str,
    node_name: str,
    duration_ms: float,
) -> None:
    """Persist execution latency (ms) for a LangGraph node or pipeline step."""
    if not settings.metrics_enabled:
        return
    with SessionLocal() as db:
        db.add(
            LatencyLog(
                bid_project_id=bid_project_id,
                phase=phase,
                node_name=node_name,
                duration_ms=round(duration_ms, 2),
            )
        )
        db.commit()


def record_retrieval(
    bid_project_id: int,
    phase: str,
    query_index: int,
    n_retrieved: int,
    n_reranked: int,
    top_score: float,
    avg_score: float,
) -> None:
    """Persist Hybrid RAG + BERT reranker telemetry to retrieval_logs."""
    if not settings.metrics_enabled:
        return
    with SessionLocal() as db:
        db.add(
            RetrievalLog(
                bid_project_id=bid_project_id,
                phase=phase,
                query_index=query_index,
                n_retrieved=n_retrieved,
                n_reranked=n_reranked,
                top_score=round(float(top_score), 4),
                avg_score=round(float(avg_score), 4),
            )
        )
        db.commit()


def record_quality(
    bid_project_id: int,
    phase: str,
    score_type: str,
    score: float,
    reasoning: str | None = None,
) -> None:
    """Persist runtime LLM-as-judge scores (e.g. groundedness) to quality_logs."""
    if not settings.metrics_enabled:
        return
    with SessionLocal() as db:
        db.add(
            QualityLog(
                bid_project_id=bid_project_id,
                phase=phase,
                score_type=score_type,
                score=round(float(score), 4),
                reasoning=reasoning,
            )
        )
        db.commit()


def record_error(
    bid_project_id: int | None,
    phase: str | None,
    error_type: str,
    message: str,
    *,
    retries: int = 0,
    traceback: str | None = None,
) -> None:
    """Persist structured error and retry telemetry to error_logs."""
    if not settings.metrics_enabled:
        return
    with SessionLocal() as db:
        db.add(
            ErrorLog(
                bid_project_id=bid_project_id,
                phase=phase,
                error_type=error_type,
                message=message,
                retries=retries,
                traceback=traceback,
            )
        )
        db.commit()
