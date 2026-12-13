"""Layer 1 — Domain classifier (rejects clearly off-topic queries before RAG runs)."""

from fastapi import HTTPException
from langchain_core.messages import HumanMessage
from pydantic import BaseModel

from app.config import settings
from app.guardrails import log_guardrail
from app.services.llm_factory import get_fast_llm, invoke_structured


class _DomainVerdict(BaseModel):
    in_domain: bool
    confidence: float
    reason: str


_DOMAIN_PROMPT = (
    "You are a domain gatekeeper for BidForge, an AI RFP Analyzer & Bid Estimator.\n"
    "Determine whether the user's message relates to analyzing an RFP, requirements, "
    "SLAs, risks, scope, architecture, staffing, pricing, timelines, or bid proposals.\n"
    "Follow-up questions like 'explain that', 'summarize section 3', or 'what is missing?' "
    "ARE in-domain.\n"
    "Only mark in_domain=false for clearly unrelated topics (recipes, sports, trivia, coding homework).\n\n"
    "<user_message>\n{message}\n</user_message>"
)


async def classify(
    message: str,
    bid_project_id: int | str | None = None,
) -> None:
    """Raise HTTP 400 if the message is clearly off-topic with high confidence."""
    if not settings.domain_classifier_enabled or not message.strip():
        return

    try:
        verdict = await invoke_structured(
            get_fast_llm(),
            _DomainVerdict,
            [HumanMessage(content=_DOMAIN_PROMPT.format(message=message))],
            bid_project_id=bid_project_id,
            phase="phase_2",
            model_name=settings.fast_llm_model,
        )
    except Exception:
        return
# test
    if (
        not verdict.in_domain
        and verdict.confidence >= settings.domain_classifier_confidence_threshold
    ):
        log_guardrail(
            bid_project_id,
            1,
            "off_topic",
            verdict.confidence,
            {"reason": verdict.reason},
        )
        raise HTTPException(
            status_code=400,
            detail="Please ask questions related to your uploaded RFP or bid proposal.",
        )
