"""Deterministic bid calibration loop — turn realized actuals into a multiplier.

Once WBS epics close on GitHub/Jira, `record_outcomes` writes one
`historical_bid_outcomes` row per epic (estimated vs. actual hours & points).
`get_calibration` aggregates those rows into a clamped multiplier [0.5..2.0]
that scales future Phase 6 bid estimates toward historical team delivery.
"""

import logging

from sqlalchemy.orm import Session

from app.models.bid import BidProject
from app.models.reference import HistoricalBidOutcome
from app.models.wbs import WorkBreakdownEpic

logger = logging.getLogger(__name__)

MIN_SAMPLES = 3
_FACTOR_MIN = 0.5
_FACTOR_MAX = 2.0


def _dominant_category(epic: WorkBreakdownEpic) -> str | None:
    """Most frequent task label on an epic — used as the calibration bucket key."""
    counts: dict[str, int] = {}
    for task in epic.tasks:
        for lbl in task.labels or []:
            counts[lbl] = counts.get(lbl, 0) + 1
    return max(counts, key=lambda k: counts[k]) if counts else None


def record_outcomes(bid_project_id: int, db: Session) -> int:
    """Persist HistoricalBidOutcome rows for closed WBS epics (idempotent)."""
    bid = db.query(BidProject).filter(BidProject.id == bid_project_id).first()
    if bid is None:
        return 0

    closed_epics = (
        db.query(WorkBreakdownEpic)
        .filter(
            WorkBreakdownEpic.bid_project_id == bid_project_id,
            WorkBreakdownEpic.remote_state == "closed",
        )
        .all()
    )
    if not closed_epics:
        return 0

    existing_epic_ids = {
        row[0]
        for row in db.query(HistoricalBidOutcome.epic_id)
        .filter(HistoricalBidOutcome.bid_project_id == bid_project_id)
        .all()
        if row[0] is not None
    }

    written = 0
    for epic in closed_epics:
        if epic.id in existing_epic_ids:
            continue
        has_hours = bool(epic.estimated_hours) and epic.actual_hours is not None
        has_points = bool(epic.estimated_points) and epic.actual_points is not None
        if not (has_hours or has_points):
            continue

        db.add(
            HistoricalBidOutcome(
                bid_project_id=bid.id,
                epic_id=epic.id,
                domain=bid.domain,
                category=_dominant_category(epic),
                estimated_hours=epic.estimated_hours,
                actual_hours=epic.actual_hours,
                estimated_points=epic.estimated_points,
                actual_points=epic.actual_points,
            )
        )
        written += 1

    if written:
        db.commit()
        logger.info("Recorded %d calibration outcome(s) for bid %s", written, bid_project_id)
    return written


def _outcome_ratio(o: HistoricalBidOutcome, metric: str = "hours") -> float | None:
    """Compute actual/estimated ratio preferring hours, falling back to points."""
    if metric == "hours" and o.estimated_hours and o.actual_hours is not None:
        return o.actual_hours / o.estimated_hours
    if o.estimated_points and o.actual_points is not None:
        return o.actual_points / o.estimated_points
    return None


def get_calibration(
    db: Session,
    domain: str | None = None,
    category: str | None = None,
    metric: str = "hours",
) -> dict:
    """Return clamped calibration multiplier from most specific bucket with >= MIN_SAMPLES.

    Fallback order: (domain + category) -> (category) -> (domain) -> global -> cold_start.
    """
    rows = db.query(HistoricalBidOutcome).all()
    valid_pairs: list[tuple[HistoricalBidOutcome, float]] = []
    for row in rows:
        ratio = _outcome_ratio(row, metric=metric)
        if ratio is not None:
            valid_pairs.append((row, ratio))

    buckets: list[tuple[str, list[float]]] = []
    if domain and category:
        buckets.append((
            f"{domain}/{category}",
            [r for o, r in valid_pairs if o.domain == domain and o.category == category],
        ))
    if category:
        buckets.append((
            f"category:{category}",
            [r for o, r in valid_pairs if o.category == category],
        ))
    if domain:
        buckets.append((
            f"domain:{domain}",
            [r for o, r in valid_pairs if o.domain == domain],
        ))
    buckets.append(("global", [r for _, r in valid_pairs]))

    for bucket_name, ratios in buckets:
        if len(ratios) >= MIN_SAMPLES:
            mean_ratio = sum(ratios) / len(ratios)
            clamped = max(_FACTOR_MIN, min(_FACTOR_MAX, mean_ratio))
            return {
                "factor": round(clamped, 3),
                "samples": len(ratios),
                "bucket": bucket_name,
            }

    return {"factor": 1.0, "samples": len(valid_pairs), "bucket": "cold_start"}


def accuracy_summary(db: Session, bid_project_id: int | None = None) -> dict:
    """Estimated-vs-actual rollup (bias % and MAE %) for the Metrics Dashboard."""
    per_epic: list[dict] = []
    est_total = 0.0
    act_total = 0.0
    abs_err_total = 0.0
    n = 0

    if bid_project_id is not None:
        epics = (
            db.query(WorkBreakdownEpic)
            .filter(
                WorkBreakdownEpic.bid_project_id == bid_project_id,
                WorkBreakdownEpic.actual_hours.isnot(None),
            )
            .all()
        )
        for e in epics:
            if not e.estimated_hours:
                continue
            est = float(e.estimated_hours)
            act = float(e.actual_hours or 0.0)
            per_epic.append({"epic": e.title, "estimated_hours": est, "actual_hours": act})
            est_total += est
            act_total += act
            abs_err_total += abs(act - est) / est
            n += 1

    cal = get_calibration(db)
    bias_pct = round(((act_total - est_total) / est_total) * 100, 1) if est_total else None
    mae_pct = round((abs_err_total / n) * 100, 1) if n else None

    return {
        "per_epic": per_epic,
        "estimated_total_hours": round(est_total, 1),
        "actual_total_hours": round(act_total, 1),
        "bias_pct": bias_pct,
        "mae_pct": mae_pct,
        "calibration_factor": cal["factor"],
        "calibration_samples": cal["samples"],
        "calibration_bucket": cal["bucket"],
    }
