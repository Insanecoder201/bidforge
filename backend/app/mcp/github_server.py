"""FastMCP server exposing GitHub Milestones & Issues tools for Phase 7 WBS sync."""

from fastmcp import FastMCP
import httpx

from app.config import settings

mcp = FastMCP("bidforge-github")

_GITHUB_API = "https://api.github.com"


def _gh_headers() -> dict[str, str]:
    if not settings.github_token:
        raise RuntimeError("GITHUB_TOKEN is not configured in .env")
    return {
        "Authorization": f"Bearer {settings.github_token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def _resolve_repo(repo: str) -> str:
    """Allow either 'owner/repo' or bare 'repo' (using settings.github_owner)."""
    if "/" in repo:
        return repo
    if not settings.github_owner:
        raise RuntimeError("GITHUB_OWNER is not configured for bare repo name")
    return f"{settings.github_owner}/{repo}"


@mcp.tool
def list_github_milestones(repo: str, state: str = "all") -> list[dict]:
    """List existing milestones in a GitHub repository (used for idempotent upsert)."""
    full_repo = _resolve_repo(repo)
    resp = httpx.get(
        f"{_GITHUB_API}/repos/{full_repo}/milestones",
        headers=_gh_headers(),
        params={"state": state, "per_page": 100},
        timeout=15.0,
    )
    resp.raise_for_status()
    return resp.json()


@mcp.tool
def create_github_milestone(
    repo: str,
    title: str,
    description: str = "",
    due_date: str = "",
) -> dict:
    """Create a GitHub Milestone representing a BidForge WBS Epic."""
    full_repo = _resolve_repo(repo)
    payload: dict = {"title": title, "description": description}
    if due_date:
        payload["due_on"] = due_date if "T" in due_date else f"{due_date}T23:59:59Z"

    resp = httpx.post(
        f"{_GITHUB_API}/repos/{full_repo}/milestones",
        headers=_gh_headers(),
        json=payload,
        timeout=15.0,
    )
    resp.raise_for_status()
    return resp.json()


@mcp.tool
def create_github_issue(
    repo: str,
    title: str,
    body: str = "",
    milestone_number: int | None = None,
    labels: list[str] | None = None,
    assignees: list[str] | None = None,
) -> dict:
    """Create a GitHub Issue linked to a milestone representing a WBS Task."""
    full_repo = _resolve_repo(repo)
    payload: dict = {"title": title, "body": body}
    if milestone_number is not None:
        payload["milestone"] = milestone_number
    if labels:
        payload["labels"] = labels
    if assignees:
        payload["assignees"] = assignees

    resp = httpx.post(
        f"{_GITHUB_API}/repos/{full_repo}/issues",
        headers=_gh_headers(),
        json=payload,
        timeout=15.0,
    )
    resp.raise_for_status()
    return resp.json()


@mcp.tool
def get_github_repo_issues(
    repo: str,
    milestone: int | None = None,
    state: str = "all",
) -> list[dict]:
    """Fetch GitHub Issues (open + closed) for bidirectional pull & calibration."""
    full_repo = _resolve_repo(repo)
    params: dict = {"state": state, "per_page": 100}
    if milestone is not None:
        params["milestone"] = milestone

    resp = httpx.get(
        f"{_GITHUB_API}/repos/{full_repo}/issues",
        headers=_gh_headers(),
        params=params,
        timeout=15.0,
    )
    resp.raise_for_status()
    return resp.json()


@mcp.tool
def get_milestone(repo: str, milestone_number: int) -> dict:
    """Fetch a single GitHub Milestone's state (open/closed) and closed_at timestamp."""
    full_repo = _resolve_repo(repo)
    resp = httpx.get(
        f"{_GITHUB_API}/repos/{full_repo}/milestones/{milestone_number}",
        headers=_gh_headers(),
        timeout=15.0,
    )
    resp.raise_for_status()
    return resp.json()
