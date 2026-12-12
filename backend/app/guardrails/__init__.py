"""5-Layer AI Guardrail Suite for BidForge.

Layers:
  0 - Prompt Injection Detection (regex + Unicode normalize + LLM semantic)
  1 - Domain Classifier (rejects off-topic non-RFP/non-bid queries)
  2 - Retrieval Gate (empty-result, provenance, and sigmoid confidence check)
  3 - Groundedness Check (LLM-as-judge against retrieved RFP chunks)
  4 - Output Monitor (canary token leak prevention)
"""

import logging

from app.database import SessionLocal
from app.models.observability import GuardrailLog

logger = logging.getLogger(__name__)


def log_guardrail(
    bid_project_id: int | str | None,
    layer: int,
    trigger: str,
    score: float | None = None,
    detail: dict | None = None,
    phase: str = "phase_2",
) -> None:
    """Persist a guardrail trigger event to guardrail_logs (never raises)."""
    pid: int | None = None
    if bid_project_id is not None and str(bid_project_id).isdigit():
        pid = int(bid_project_id)

    try:
        with SessionLocal() as db:
            db.add(
                GuardrailLog(
                    bid_project_id=pid,
                    phase=phase,
                    layer=layer,
                    trigger=trigger,
                    score=score,
                    detail=detail,
                )
            )
            db.commit()
    except Exception as exc:
        logger.warning("Failed to persist guardrail log (%s): %s", trigger, exc)
