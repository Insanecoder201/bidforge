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
