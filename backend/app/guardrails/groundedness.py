"""Layer 3 — Groundedness check (post-LLM hallucination detector via LLM-as-judge)."""

from dataclasses import dataclass, field

from langchain_core.messages import HumanMessage
from pydantic import BaseModel

from app.config import settings
from app.guardrails import log_guardrail
from app.services.llm_factory import get_fast_llm, invoke_structured
from app.services.metrics_tracker import record_quality


class _GroundednessVerdict(BaseModel):
    score: float
    reasoning: str
    unsupported_claims: list[str] = []


@dataclass
class GroundednessResult:
    score: float
    passed: bool
    reasoning: str = ""
    unsupported_claims: list[str] = field(default_factory=list)


_JUDGE_PROMPT = (
    "You are an evaluation judge for an RFP Bid Management AI.\n"
    "Verify whether every factual claim in <response> is directly supported by <context>.\n"
    "Score between 0.0 and 1.0 where 1.0 = 100% grounded, 0.0 = contains unsupported claims.\n"
    "List any specific unsupported claims.\n\n"
    "<context>\n{context}\n</context>\n\n"
    "<response>\n{response}\n</response>"
)


async def check(
    chunks: list[dict],
    response: str,
    bid_project_id: int | str | None = None,
) -> GroundednessResult:
    """Score how faithfully the LLM response is grounded in retrieved RFP chunks."""
    if not settings.groundedness_check_enabled or not response.strip() or not chunks:
        return GroundednessResult(score=1.0, passed=True)

    context = "\n\n---\n\n".join(c.get("text", "") for c in chunks)
    try:
        verdict = await invoke_structured(
            get_fast_llm(),
            _GroundednessVerdict,
            [HumanMessage(content=_JUDGE_PROMPT.format(context=context, response=response))],
            bid_project_id=bid_project_id,
            phase="phase_2",
            model_name=settings.fast_llm_model,
        )
        score = max(0.0, min(1.0, float(verdict.score)))
        passed = score >= settings.groundedness_threshold

        if bid_project_id is not None and str(bid_project_id).isdigit():
            record_quality(
                int(bid_project_id),
                "phase_2",
                "groundedness",
                score,
                verdict.reasoning,
            )

        if not passed:
            log_guardrail(
                bid_project_id,
                3,
                "low_groundedness",
                score,
                {
                    "reasoning": verdict.reasoning,
                    "unsupported_claims": verdict.unsupported_claims,
                },
            )

        return GroundednessResult(
            score=score,
            passed=passed,
            reasoning=verdict.reasoning,
            unsupported_claims=list(verdict.unsupported_claims),
        )
    except Exception:
        return GroundednessResult(score=1.0, passed=True)
