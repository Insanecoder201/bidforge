import secrets

from pydantic_settings import BaseSettings, SettingsConfigDict

_RUNTIME_CANARY = secrets.token_hex(10)


class Settings(BaseSettings):
    # LLM Configuration
    main_llm_provider: str = "openai"
    main_llm_model: str = "gpt-5.4-mini"
    fast_llm_provider: str = "openai"
    fast_llm_model: str = "gpt-5.4-nano"
    temperature: float = 0.2

    openai_api_key: str = ""
    google_api_key: str = ""
    anthropic_api_key: str = ""

    # Persistence
    app_db_path: str = "sqlite:///./app.db"
    bid_state_db_path: str = "./bid_state.db"
    chroma_persist_path: str = "./chroma_db"
    embedding_dimensions: int = 1536

    # Local PII / NDA Scrubbing
    pii_encryption_key: str = ""
    pii_detection_enabled: bool = True
    pii_review_gate: bool = True
    pii_min_confidence: float = 0.5

    # Document Parsing & Chunking
    max_file_size_mb: int = 15
    extraction_quality_threshold: float = 0.85
    chunk_size_min_tokens: int = 50
    chunk_size_max_tokens: int = 800

    # Hybrid RAG
    top_k_retrieval: int = 20
    top_n_rerank: int = 4
    query_rewrite_count: int = 3

    # 5-Layer Guardrails
    prompt_injection_detection_enabled: bool = True
    injection_llm_confidence_threshold: float = 0.80
    domain_classifier_enabled: bool = True
    domain_classifier_confidence_threshold: float = 0.85
    retrieval_gate_enabled: bool = True
    retrieval_confidence_threshold: float = 0.2
    groundedness_check_enabled: bool = True
    groundedness_threshold: float = 0.7
    output_monitor_enabled: bool = True
    prompt_canary_token: str = _RUNTIME_CANARY
    max_cost_per_workflow_usd: float = 0.50

    # External Sync (FastMCP)
    sync_provider: str = "github"
    github_token: str = ""
    github_owner: str = ""
    github_repo: str = ""

    # API Security
    api_key: str = ""
    cors_origins: str = "http://localhost:3000"

    # Seed
    faker_seed: int = 42

    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")


settings = Settings()
