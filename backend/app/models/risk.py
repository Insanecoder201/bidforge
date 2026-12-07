from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base
from app.models.enums import RiskAction, RiskLevel, RiskStatus


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class RiskClarification(Base):
    """Ambiguity, vague SLA, missing requirement, or contradiction found in an RFP."""

    __tablename__ = "risk_clarifications"
    __table_args__ = (
        Index("ix_risk_clarifications_bid_project_id", "bid_project_id"),
        UniqueConstraint("bid_project_id", "fingerprint", name="uq_risk_bid_fingerprint"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    bid_project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("bid_projects.id"), nullable=False
    )

    # Deduplication key (SHA-256 of level + normalized excerpt) to prevent duplicate rows across scans
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)

    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)

    level: Mapped[RiskLevel] = mapped_column(SAEnum(RiskLevel), nullable=False)
    impact: Mapped[str] = mapped_column(String(20), default="medium", nullable=False)
    status: Mapped[RiskStatus] = mapped_column(
        SAEnum(RiskStatus), default=RiskStatus.open, nullable=False
    )
    action: Mapped[RiskAction | None] = mapped_column(SAEnum(RiskAction), nullable=True)
    answer: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Provenance back to the exact RFP location
    source_sentence: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_section: Mapped[str | None] = mapped_column(String(200), nullable=True)
    source_page: Mapped[int | None] = mapped_column(Integer, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, onupdate=_utcnow)
