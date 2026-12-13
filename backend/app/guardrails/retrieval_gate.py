"""Layer 2 — Retrieval quality gate (zero-LLM pre-generation check)."""

from dataclasses import dataclass, field
import math

from app.config import settings
from app.guardrails import log_guardrail


def _sigmoid(x: float) -> float:
    """Map unbounded BERT logits (-inf..+inf) into [0..1] safely without OverflowError."""
    if x >= 0:
        return 1.0 / (1.0 + math.exp(-x))
    exp_x = math.exp(x)
    return exp_x / (1.0 + exp_x)


@dataclass
class GateResult:
    status: str  # "pass" | "no_results" | "provenance_mismatch" | "low_confidence"
    message: str | None = None
    chunks: list[dict] = field(default_factory=list)


def evaluate(
    chunks: list[dict],
    bid_project_id: int | str,
    scores: list[float],
) -> GateResult:
    """Verify non-empty retrieval, project provenance, and confidence threshold."""
    pid_str = str(bid_project_id)

    # 1. Always block empty retrieval (even if retrieval_gate_enabled=False)
    if not chunks:
        log_guardrail(pid_str, 2, "no_results", None, {"n_chunks": 0})
        return GateResult(
            status="no_results",
            message=(
                "This topic doesn't appear to be covered in your uploaded RFP. "
                "Please upload documents containing this information, or ask about "
                "content that's already uploaded."
            ),
        )

    if not settings.retrieval_gate_enabled:
        return GateResult(status="pass", chunks=chunks)

    # 2. Provenance guard: ensure every chunk belongs to this bid project
    mismatched = [c for c in chunks if str(c.get("bid_project_id", "")) != pid_str]
    if mismatched:
        log_guardrail(
            pid_str,
            2,
            "provenance_mismatch",
            None,
            {"mismatched_count": len(mismatched), "total": len(chunks)},
        )
        return GateResult(
            status="provenance_mismatch",
            message="Retrieved content could not be verified against your RFP.",
        )

    # 3. Confidence guard: normalize max BERT logit via sigmoid
    top_score = _sigmoid(max(scores)) if scores else 0.0
    if top_score < settings.retrieval_confidence_threshold:
        log_guardrail(
            pid_str,
            2,
            "low_confidence",
            top_score,
            {"top_score": round(top_score, 4), "threshold": settings.retrieval_confidence_threshold},
        )
        return GateResult(
            status="low_confidence",
            message=(
                "I couldn't find enough relevant detail about this in your RFP. "
                "Try asking more specifically about what's in the document."
            ),
        )

    return GateResult(status="pass", chunks=chunks)
