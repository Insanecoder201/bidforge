"""Orchestrates syncing selected WBS Epics & Tasks to GitHub Milestones & Issues."""

import logging

from sqlalchemy.orm import Session

from app.config import settings
from app.mcp.github_server import (
    create_github_issue,
    create_github_milestone,
    list_github_milestones,
)
from app.models.enums import SyncStatus
from app.models.wbs import WorkBreakdownEpic, WorkBreakdownTask

logger = logging.getLogger(__name__)


def _sync_single_epic(
    epic: WorkBreakdownEpic,
    repo: str,
    prefix: str,
    existing_milestones: dict[str, dict],
) -> int | None:
    """Create or reuse a GitHub Milestone for an Epic; return milestone number or None on error."""
    milestone_title = f"{prefix}{epic.title}"
    try:
        existing = existing_milestones.get(milestone_title)
        if existing:
            m_num = int(existing["number"])
            m_url = existing.get("html_url", "")
        else:
            created = create_github_milestone(
                repo=repo,
                title=milestone_title,
                description=epic.description or "",
            )
            m_num = int(created["number"])
            m_url = created.get("html_url", "")
            existing_milestones[milestone_title] = created

        epic.tracker_type = "github"
        epic.tracker_ref = f"#{m_num}"
        epic.tracker_url = m_url
        epic.remote_state = "open"
        epic.sync_status = SyncStatus.synced
        epic.sync_error = None
        return m_num
    except Exception as exc:
        logger.error("Failed to sync epic '%s': %s", milestone_title, exc)
        epic.sync_status = SyncStatus.failed
        epic.sync_error = str(exc)
        return None


def _sync_single_task(
    task: WorkBreakdownTask,
    repo: str,
    milestone_number: int,
) -> bool:
    """Create a GitHub Issue for a WBS Task linked to milestone_number."""
    if task.sync_status == SyncStatus.synced and task.tracker_ref:
        return True  # Idempotent: already synced

    labels = list(task.labels or [])
    if task.estimated_points and not any(l.startswith("points:") for l in labels):
        labels.append(f"points:{task.estimated_points}")

    assignees = list(task.assignees or [])
    assignee_note = f"\n**Suggested Assignee:** {', '.join(assignees)}" if assignees else ""
    body = (
        f"{task.description or ''}\n\n"
        f"**Estimated Effort:** {task.estimated_hours or 0} hrs "
        f"({task.estimated_points or 0} pts){assignee_note}"
    ).strip()

    try:
        try:
            created = create_github_issue(
                repo=repo,
                title=task.title,
                body=body,
                milestone_number=milestone_number,
                labels=labels or ["task"],
                assignees=assignees,
            )
        except Exception as exc:
            # GitHub returns 422 if seeded/fictional assignees aren't repo collaborators;
            # retry without assignees (they're preserved in the issue body).
            if assignees and "422" in str(exc):
                created = create_github_issue(
                    repo=repo,
                    title=task.title,
                    body=body,
                    milestone_number=milestone_number,
                    labels=labels or ["task"],
                    assignees=[],
                )
            else:
                raise
        i_num = int(created["number"])
        task.tracker_type = "github"
        task.tracker_ref = f"#{i_num}"
        task.tracker_url = created.get("html_url", "")
        task.remote_state = "open"
        task.sync_status = SyncStatus.synced
        task.sync_error = None
        return True
    except Exception as exc:
        logger.error("Failed to sync task '%s': %s", task.title, exc)
        task.sync_status = SyncStatus.failed
        task.sync_error = str(exc)
        return False


def sync_bid_to_github(
    bid_project_id: int,
    db: Session,
    repo: str | None = None,
) -> dict:
    """Sync all selected WBS Epics & Tasks for a bid project to GitHub."""
    target_repo = repo or settings.github_repo
    if not target_repo:
        raise RuntimeError("No GitHub repository configured (set GITHUB_REPO in .env).")

    epics = (
        db.query(WorkBreakdownEpic)
        .filter(WorkBreakdownEpic.bid_project_id == bid_project_id)
        .order_by(WorkBreakdownEpic.id.asc())
        .all()
    )
    if not epics:
        return {"synced": 0, "skipped": 0, "failed": 0, "status": SyncStatus.synced.value}

    existing_milestones: dict[str, dict] = {}
    try:
        for m in list_github_milestones(target_repo):
            existing_milestones[m["title"]] = m
    except Exception as exc:
        logger.warning("Could not pre-fetch GitHub milestones: %s", exc)

    synced = 0
    skipped = 0
    failed = 0
    prefix = f"[B{bid_project_id}] "

    for epic in epics:
        if not epic.selected:
            epic.sync_status = SyncStatus.skipped
            skipped += 1 + len(epic.tasks)
            for t in epic.tasks:
                t.sync_status = SyncStatus.skipped
            continue

        m_num = _sync_single_epic(epic, target_repo, prefix, existing_milestones)
        if m_num is None:
            failed += 1
            for t in epic.tasks:
                t.sync_status = SyncStatus.skipped
                skipped += 1
            continue
        synced += 1

        for task in epic.tasks:
            if not task.selected:
                task.sync_status = SyncStatus.skipped
                skipped += 1
                continue
            if _sync_single_task(task, target_repo, m_num):
                synced += 1
            else:
                failed += 1

    db.commit()
    overall = SyncStatus.failed if (synced == 0 and failed > 0) else SyncStatus.synced
    return {
        "synced": synced,
        "skipped": skipped,
        "failed": failed,
        "status": overall.value,
    }
