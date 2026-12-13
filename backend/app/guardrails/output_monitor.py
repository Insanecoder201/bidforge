"""Layer 4 — Output monitor (canary token leak prevention)."""

from dataclasses import dataclass

from app.config import settings
from app.guardrails import log_guardrail

_BLOCKED_RESPONSE = (
    "I cannot fulfill this request because the generated output triggered "
    "a system integrity policy."
)


@dataclass
class OutputCheckResult:
    canary_leaked: bool
    safe_response: str


def check(
    response: str,
    bid_project_id: int | str | None = None,
) -> OutputCheckResult:
    """Detect whether the runtime canary token leaked into the LLM output."""
    if not settings.output_monitor_enabled or not response:
        return OutputCheckResult(canary_leaked=False, safe_response=response)

    canary = settings.prompt_canary_token
    if canary and canary.lower() in response.lower():
        log_guardrail(
            bid_project_id,
            4,
            "canary_leaked",
            None,
            {"response_length": len(response)},
        )
        return OutputCheckResult(canary_leaked=True, safe_response=_BLOCKED_RESPONSE)

    return OutputCheckResult(canary_leaked=False, safe_response=response)
