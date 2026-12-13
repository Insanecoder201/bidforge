"""Provider-agnostic LLM factory (OpenAI, Google Gemini, Anthropic).

Reads MAIN_LLM_PROVIDER / FAST_LLM_PROVIDER from settings so providers
and models can be swapped via .env without changing application code.
"""

from functools import lru_cache

from langchain_core.language_models.chat_models import BaseChatModel

from app.config import settings


@lru_cache(maxsize=8)
def _build_llm(provider: str, model: str, streaming: bool = False) -> BaseChatModel:
    """Instantiate and cache a LangChain chat model for the given provider."""
    p = provider.strip().lower()

    if p == "openai":
        from langchain_openai import ChatOpenAI

        kwargs: dict = {
            "model": model,
            "temperature": settings.temperature,
            "api_key": settings.openai_api_key,
            "streaming": streaming,
        }
        if streaming:
            # Ensures OpenAI emits exact token usage on the final streamed chunk
            kwargs["stream_options"] = {"include_usage": True}
        return ChatOpenAI(**kwargs)

    if p == "google":
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(
            model=model,
            temperature=settings.temperature,
            google_api_key=settings.google_api_key,
        )

    if p == "anthropic":
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(
            model=model,
            temperature=settings.temperature,
            api_key=settings.anthropic_api_key,
        )

    raise ValueError(f"Unsupported LLM provider: {provider!r}")


def get_llm(streaming: bool = False) -> BaseChatModel:
    """Main reasoning model (proposals, RAG chat, staffing, estimation, epics)."""
    return _build_llm(
        settings.main_llm_provider,
        settings.main_llm_model,
        streaming=streaming,
    )


def get_fast_llm() -> BaseChatModel:
    """Fast, low-cost model (query rewriting, domain classifier, LLM-as-judge)."""
    return _build_llm(
        settings.fast_llm_provider,
        settings.fast_llm_model,
        streaming=False,
    )


from typing import TypeVar

from pydantic import BaseModel

_T = TypeVar("_T", bound=BaseModel)


async def invoke_structured(
    llm: BaseChatModel,
    schema: type[_T],
    messages: list,
    *,
    bid_project_id: int | str | None = None,
    phase: str = "phase_2",
    model_name: str | None = None,
) -> _T:
    """Invoke an LLM with structured output (include_raw=True) and record exact tokens."""
    from app.services.metrics_tracker import extract_token_usage, record_tokens

    structured = llm.with_structured_output(schema, include_raw=True)
    res: dict = await structured.ainvoke(messages)

    raw_msg = res.get("raw")
    if raw_msg is not None and bid_project_id is not None and str(bid_project_id).isdigit():
        inp, out = extract_token_usage(raw_msg)
        if inp or out:
            resolved_model = model_name or getattr(llm, "model_name", None) or settings.fast_llm_model
            record_tokens(int(bid_project_id), phase, resolved_model, inp, out)

    parsed = res.get("parsed")
    if parsed is None:
        raise ValueError(f"Structured output parsing failed: {res.get('parsing_error')}")
    return parsed
