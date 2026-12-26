"""Bidirectional sync — pull GitHub Issue/Milestone state & actuals into SQLite.

Closes the estimation feedback loop by reading realized `actual-points:N` and
`actual-hours:N` labels on closed GitHub Issues and calling `record_outcomes()`.
"""

from datetime import datetime
import logging
import re

from sqlalchemy.orm import Session

from app.config import settings
from app.mcp.github_server import get_github_repo_issues, get_milestone
from app.models.wbs import WorkBreakdownEpic, WorkBreakdownTask
from app.services.calibration import record_outcomes

logger = logging.getLogger(__name__)

_ACTUAL_POINTS_RE = re.compile(r"^actual-points\s*[:=]\s*(\d+)$", re.IGNORECASE)
_POINTS_RE = re.compile(r"^points\s*[:=]\s*(\d+)$", re.IGNORECASE)
_ACTUAL_HOURS_RE = re.compile(r"^actual-hours\s*[:=]\s*(\d+(?:\.\d+)?)$", re.IGNORECASE)


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).replace(tzinfo=None)
    except (ValueError, AttributeError):
        return None


def _ref_number(tracker_ref: str | None) -> int | None:
    if not tracker_ref:
        return None
    cleaned = tracker_ref.lstrip("#").strip()
    return int(cleaned) if cleaned.isdigit() else None


def _extract_actuals(issue: dict, task: WorkBreakdownTask) -> tuple[int, float]:
    """Resolve (actual_points, actual_hours) from GitHub issue labels or fallback."""
    labels = [
        lbl.get("name", "") if isinstance(lbl, dict) else str(lbl)
        for lbl in (issue.get("labels") or [])
    ]

    actual_pts: int | None = None
    planned_pts: int | None = None
    actual_hrs: float | None = None

    for name in labels:
        if m := _ACTUAL_POINTS_RE.match(name.strip()):
            actual_pts = int(m.group(1))
        elif m := _POINTS_RE.match(name.strip()):
            planned_pts = int(m.group(1))
        elif m := _ACTUAL_HOURS_RE.match(name.strip()):
            actual_hrs = float(m.group(1))

    is_closed = issue.get("state") == "closed"
    if actual_pts is None:
        if is_closed:
            actual_pts = planned_pts if planned_pts is not None else (task.estimated_points or 0)
        else:
            actual_pts = 0

    if actual_hrs is None:
        if is_closed and task.estimated_hours:
            if task.estimated_points and task.estimated_points > 0:
                actual_hrs = round(
                    float(task.estimated_hours) * (actual_pts / task.estimated_points), 1
                )
            else:
                actual_hrs = float(task.estimated_hours)
        else:
            actual_hrs = 0.0

    return actual_pts, actual_hrs


def pull_bid_from_github(
    bid_project_id: int,
    db: Session,
    repo: str | None = None,
) -> dict:
    """Pull remote GitHub state into wbs_epics/wbs_tasks and record calibration outcomes."""
    target_repo = repo or settings.github_repo
    if not target_repo:
        raise RuntimeError("No GitHub repository configured (set GITHUB_REPO in .env).")

    epics = (
        db.query(WorkBreakdownEpic)
        .filter(WorkBreakdownEpic.bid_project_id == bid_project_id)
        .all()
    )

    epics_updated = 0
    tasks_updated = 0

    for epic in epics:
        m_num = _ref_number(epic.tracker_ref)
        if m_num is None:
            continue

        try:
            ms = get_milestone(target_repo, m_num)
            epic.remote_state = ms.get("state")
            epic.closed_at = _parse_iso(ms.get("closed_at"))
            epics_updated += 1
        except Exception as exc:
            logger.warning("Could not fetch milestone #%d: %s", m_num, exc)
            continue

        try:
            issues = get_github_repo_issues(target_repo, milestone=m_num, state="all")
            issue_map = {int(iss["number"]): iss for iss in issues if "number" in iss}
        except Exception as exc:
            logger.warning("Could not fetch issues for milestone #%d: %s", m_num, exc)
            continue

        epic_pts = 0
        epic_hrs = 0.0
        for task in epic.tasks:
            i_num = _ref_number(task.tracker_ref)
            if i_num is None or i_num not in issue_map:
                continue
            iss = issue_map[i_num]
            task.remote_state = iss.get("state")
            task.closed_at = _parse_iso(iss.get("closed_at"))
            pts, hrs = _extract_actuals(iss, task)
            task.actual_points = pts
            task.actual_hours = hrs
            epic_pts += pts
            epic_hrs += hrs
            tasks_updated += 1

        epic.actual_points = epic_pts
        epic.actual_hours = round(epic_hrs, 1)
        if epic.tasks and all(t.remote_state == "closed" for t in epic.tasks):
            epic.remote_state = "closed"

    db.commit()
    outcomes_recorded = record_outcomes(bid_project_id, db)

    return {
        "epics_updated": epics_updated,
        "tasks_updated": tasks_updated,
        "outcomes_recorded": outcomes_recorded,
    }
