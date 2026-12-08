from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Consultant(Base):
    """Internal delivery consultant / engineer available for RFP staffing (Phase 5)."""

    __tablename__ = "consultants"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(120), nullable=False)
    hourly_rate_usd: Mapped[float] = mapped_column(Float, default=125.0, nullable=False)
    availability_pct: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    active_projects_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    github_handle: Mapped[str | None] = mapped_column(String(100), nullable=True)

    skills: Mapped[list["ConsultantSkill"]] = relationship(
        back_populates="consultant", cascade="all, delete-orphan"
    )


class Skill(Base):
    """Normalized technical or domain skill tag."""

    __tablename__ = "skills"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)


class ConsultantSkill(Base):
    """Many-to-many join table linking consultants to skills with proficiency (1-5)."""

    __tablename__ = "consultant_skills"
    __table_args__ = (
        Index("ix_consultant_skills_consultant_id", "consultant_id"),
        Index("ix_consultant_skills_skill_id", "skill_id"),
    )

    consultant_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("consultants.id"), primary_key=True
    )
    skill_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("skills.id"), primary_key=True
    )
    proficiency: Mapped[int] = mapped_column(Integer, default=3, nullable=False)

    consultant: Mapped["Consultant"] = relationship(back_populates="skills")
    skill: Mapped["Skill"] = relationship()


class ApprovedArchitecture(Base):
    """Enterprise-approved technologies and patterns for Phase 4 recommendations."""

    __tablename__ = "approved_architectures"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    category: Mapped[str] = mapped_column(String(50), nullable=False)
    approved: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    rationale: Mapped[str | None] = mapped_column(Text, nullable=True)


class HistoricalBidOutcome(Base):
    """Realized delivery vs. bid estimate used by the Phase 6 calibration loop."""

    __tablename__ = "historical_bid_outcomes"
    __table_args__ = (
        Index("ix_historical_bid_outcomes_domain_category", "domain", "category"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    bid_project_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("bid_projects.id"), nullable=True
    )
    epic_id: Mapped[int | None] = mapped_column(Integer, nullable=True)

    domain: Mapped[str | None] = mapped_column(String(120), nullable=True)
    category: Mapped[str | None] = mapped_column(String(80), nullable=True)

    estimated_hours: Mapped[float | None] = mapped_column(Float, nullable=True)
    actual_hours: Mapped[float | None] = mapped_column(Float, nullable=True)
    estimated_points: Mapped[int | None] = mapped_column(Integer, nullable=True)
    actual_points: Mapped[int | None] = mapped_column(Integer, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
