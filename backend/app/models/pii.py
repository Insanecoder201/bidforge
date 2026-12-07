from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class PIIDetection(Base):
    """Stores a detected PII/NDA span with Fernet-encrypted original text."""

    __tablename__ = "pii_detections"
    __table_args__ = (Index("ix_pii_detections_document_id", "document_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("rfp_documents.id"), nullable=False
    )

    # Fernet-encrypted original text (never stored as plaintext)
    text_original: Mapped[str] = mapped_column(String(1000), nullable=False)
    text_replacement: Mapped[str] = mapped_column(String(1000), nullable=False)
    pii_type: Mapped[str] = mapped_column(String(100), nullable=False)
    detection_method: Mapped[str] = mapped_column(String(32), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)

    # Exact character offsets in the parsed document for deterministic redaction
    start_offset: Mapped[int] = mapped_column(Integer, nullable=False)
    end_offset: Mapped[int] = mapped_column(Integer, nullable=False)

    confirmed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    overridden: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)


class PIIIngestionLog(Base):
    """Audit trail of PII detection and redaction events per RFP document."""

    __tablename__ = "pii_ingestion_logs"
    __table_args__ = (
        Index("ix_pii_ingestion_logs_bid_project_id", "bid_project_id"),
        Index("ix_pii_ingestion_logs_document_id", "document_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    bid_project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("bid_projects.id"), nullable=False
    )
    document_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("rfp_documents.id"), nullable=True
    )
    event: Mapped[str] = mapped_column(String(255), nullable=False)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
