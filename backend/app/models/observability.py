from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Metric(Base):
    """Token usage and USD cost per LLM call, phase, and model."""

    __tablename__ = "metrics"
    __table_args__ = (Index("ix_metrics_bid_project_id", "bid_project_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    bid_project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("bid_projects.id"), nullable=False
    )
    phase: Mapped[str] = mapped_column(String(100), nullable=False)
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    cost_usd: Mapped[float] = mapped_column(Float, nullable=False)
    is_estimated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class LatencyLog(Base):
    """Execution duration in milliseconds per LangGraph node or pipeline step."""

    __tablename__ = "latency_logs"
    __table_args__ = (Index("ix_latency_logs_bid_project_id", "bid_project_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    bid_project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("bid_projects.id"), nullable=False
    )
    phase: Mapped[str] = mapped_column(String(100), nullable=False)
    node_name: Mapped[str] = mapped_column(String(255), nullable=False)
    duration_ms: Mapped[float] = mapped_column(Float, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class ErrorLog(Base):
    """Structured error and retry telemetry across phases."""

    __tablename__ = "error_logs"
    __table_args__ = (Index("ix_error_logs_bid_project_id", "bid_project_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    bid_project_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("bid_projects.id"), nullable=True
    )
    phase: Mapped[str | None] = mapped_column(String(100), nullable=True)
    error_type: Mapped[str] = mapped_column(String(255), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    retries: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    traceback: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class QualityLog(Base):
    """Runtime quality scores (e.g., groundedness LLM-as-judge)."""

    __tablename__ = "quality_logs"
    __table_args__ = (Index("ix_quality_logs_bid_project_id", "bid_project_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    bid_project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("bid_projects.id"), nullable=False
    )
    phase: Mapped[str] = mapped_column(String(100), nullable=False)
    score_type: Mapped[str] = mapped_column(String(100), nullable=False)
    score: Mapped[float] = mapped_column(Float, nullable=False)
    reasoning: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class RetrievalLog(Base):
    """Hybrid RAG retrieval & BERT reranker telemetry per query."""

    __tablename__ = "retrieval_logs"
    __table_args__ = (Index("ix_retrieval_logs_bid_project_id", "bid_project_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    bid_project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("bid_projects.id"), nullable=False
    )
    phase: Mapped[str] = mapped_column(String(100), nullable=False)
    query_index: Mapped[int] = mapped_column(Integer, nullable=False)
    n_retrieved: Mapped[int] = mapped_column(Integer, nullable=False)
    n_reranked: Mapped[int] = mapped_column(Integer, nullable=False)
    top_score: Mapped[float] = mapped_column(Float, nullable=False)
    avg_score: Mapped[float] = mapped_column(Float, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class GuardrailLog(Base):
    """Audit log for all 5 guardrail layers (injection, domain, gate, groundedness, canary)."""

    __tablename__ = "guardrail_logs"
    __table_args__ = (Index("ix_guardrail_logs_bid_project_id", "bid_project_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    bid_project_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("bid_projects.id"), nullable=True
    )
    phase: Mapped[str] = mapped_column(String(100), nullable=False)
    layer: Mapped[int] = mapped_column(Integer, nullable=False)
    trigger: Mapped[str] = mapped_column(String(100), nullable=False)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    detail: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class EvalResult(Base):
    """CI/CD evaluation harness results per run and grader."""

    __tablename__ = "eval_results"
    __table_args__ = (
        Index("ix_eval_results_run_id", "run_id"),
        Index("ix_eval_results_grader", "grader"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(64), nullable=False)
    grader: Mapped[str] = mapped_column(String(100), nullable=False)
    passed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    score: Mapped[float] = mapped_column(Float, nullable=False)
    reasoning: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
