from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base
from app.models.enums import SyncStatus


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class WorkBreakdownEpic(Base):
    """High-level WBS deliverable epic mapped to a GitHub Milestone or Jira Epic."""

    __tablename__ = "wbs_epics"
    __table_args__ = (Index("ix_wbs_epics_bid_project_id", "bid_project_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    bid_project_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("bid_projects.id"), nullable=False
    )

    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Dual-metric estimation & realized actuals (populated via bidirectional pull)
    estimated_points: Mapped[int | None] = mapped_column(Integer, nullable=True)
    actual_points: Mapped[int | None] = mapped_column(Integer, nullable=True)
    estimated_hours: Mapped[float | None] = mapped_column(Float, nullable=True)
    actual_hours: Mapped[float | None] = mapped_column(Float, nullable=True)

    selected: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # External tracker references
    remote_state: Mapped[str | None] = mapped_column(String(20), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    tracker_ref: Mapped[str | None] = mapped_column(String(200), nullable=True)
    tracker_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    tracker_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    sync_status: Mapped[SyncStatus] = mapped_column(
        SAEnum(SyncStatus), default=SyncStatus.pending, nullable=False
    )
    sync_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)

    tasks: Mapped[list["WorkBreakdownTask"]] = relationship(
        back_populates="epic", cascade="all, delete-orphan"
    )


class WorkBreakdownTask(Base):
    """Granular WBS story/task mapped to a GitHub Issue or Jira Story."""

    __tablename__ = "wbs_tasks"
    __table_args__ = (Index("ix_wbs_tasks_epic_id", "epic_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    epic_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("wbs_epics.id"), nullable=False
    )

    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    estimated_points: Mapped[int | None] = mapped_column(Integer, nullable=True)
    actual_points: Mapped[int | None] = mapped_column(Integer, nullable=True)
    estimated_hours: Mapped[float | None] = mapped_column(Float, nullable=True)
    actual_hours: Mapped[float | None] = mapped_column(Float, nullable=True)

    selected: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # Native JSON lists (avoids manual json.loads/dumps boilerplate)
    labels: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    assignees: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)

    # External tracker references
    remote_state: Mapped[str | None] = mapped_column(String(20), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    tracker_ref: Mapped[str | None] = mapped_column(String(200), nullable=True)
    tracker_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    tracker_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    sync_status: Mapped[SyncStatus] = mapped_column(
        SAEnum(SyncStatus), default=SyncStatus.pending, nullable=False
    )
    sync_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)

    epic: Mapped["WorkBreakdownEpic"] = relationship(back_populates="tasks")
