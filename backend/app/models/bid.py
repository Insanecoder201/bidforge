from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base
from app.models.enums import BidPhase, BidStatus, DocumentStatus


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class BidProject(Base):
    """Root container for a single client RFP -> Bid Response workflow."""

    __tablename__ = "bid_projects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    client_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    domain: Mapped[str | None] = mapped_column(String(255), nullable=True)

    phase: Mapped[BidPhase] = mapped_column(
        SAEnum(BidPhase), default=BidPhase.redaction, nullable=False
    )
    status: Mapped[BidStatus] = mapped_column(
        SAEnum(BidStatus), default=BidStatus.draft, nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, onupdate=_utcnow)

    # Structured outputs from Phases 3-7
    deliverables_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    architecture_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    staffing_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    bid_estimates_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    # External tracker sync settings (GitHub / Jira)
    sync_provider: Mapped[str | None] = mapped_column(String(50), nullable=True)
    sync_config: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    documents: Mapped[list["RFPDocument"]] = relationship(
        back_populates="bid_project", cascade="all, delete-orphan"
    )
    bid_responses: Mapped[list["BidResponse"]] = relationship(
        back_populates="bid_project", cascade="all, delete-orphan"
    )
    response_state: Mapped["BidResponseState | None"] = relationship(
        back_populates="bid_project", uselist=False, cascade="all, delete-orphan"
    )


class RFPDocument(Base):
    """Uploaded client RFP file (PDF/DOCX) and its anonymization lifecycle."""

    __tablename__ = "rfp_documents"
    __table_args__ = (Index("ix_rfp_documents_bid_project_id", "bid_project_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    bid_project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("bid_projects.id"), nullable=False
    )
    filename: Mapped[str] = mapped_column(String(500), nullable=False)
    upload_ts: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    anonymized_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    status: Mapped[DocumentStatus] = mapped_column(
        SAEnum(DocumentStatus), default=DocumentStatus.uploaded, nullable=False
    )

    bid_project: Mapped["BidProject"] = relationship(back_populates="documents")
    bid_responses: Mapped[list["BidResponse"]] = relationship(back_populates="document")


class BidResponse(Base):
    """Generated 10-section Bid Response Proposal and exported .docx path."""

    __tablename__ = "bid_responses"
    __table_args__ = (
        Index("ix_bid_responses_bid_project_id", "bid_project_id"),
        Index("ix_bid_responses_document_id", "document_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    bid_project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("bid_projects.id"), nullable=False
    )
    document_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("rfp_documents.id"), nullable=False
    )
    content_path: Mapped[str] = mapped_column(String(500), nullable=False)
    sections_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    template_version: Mapped[str | None] = mapped_column(String(10), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)

    bid_project: Mapped["BidProject"] = relationship(back_populates="bid_responses")
    document: Mapped["RFPDocument"] = relationship(back_populates="bid_responses")


class BidResponseState(Base):
    """Working draft state of the Bid Response during refinement."""

    __tablename__ = "bid_response_state"
    __table_args__ = (
        UniqueConstraint("bid_project_id"),
        Index("ix_bid_response_state_bid_project_id", "bid_project_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    bid_project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("bid_projects.id"), nullable=False
    )
    state_json: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, onupdate=_utcnow)

    bid_project: Mapped["BidProject"] = relationship(back_populates="response_state")
