"""
Builds today's DailySnapshot rows (one per role_category) from the postings
table. Run right after ingest.py, either back-to-back locally or as the next
step in the same GitHub Actions job.

Kept as a separate script (not folded into ingest.py) so aggregation logic
can be re-run independently to backfill/fix historical snapshots without
re-hitting the job APIs.
"""

import logging
import statistics
import sys
import os
from datetime import date, datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import SessionLocal
from app.models import Posting, DailySnapshot

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

ROLE_CATEGORIES = [
    "Data Analyst",
    "Business Analyst",
    "Analytics Engineer",
    "BI Developer",
    "Applied AI",
    "Data Scientist",
    "Data Engineer",
]


def median_or_none(values: list[float]) -> float | None:
    clean = [v for v in values if v is not None]
    return statistics.median(clean) if clean else None


def run(snapshot_date: date | None = None):
    snapshot_date = snapshot_date or date.today()
    db = SessionLocal()

    try:
        for role in ROLE_CATEGORIES:
            postings = (
                db.query(Posting)
                .filter(Posting.role_category == role, Posting.is_active == True)  # noqa: E712
                .all()
            )

            active_count = len(postings)
            new_count = sum(
                1 for p in postings
                if p.first_seen_at and p.first_seen_at.date() == snapshot_date
            )
            remote_count = sum(1 for p in postings if p.is_remote)
            remote_pct = (remote_count / active_count * 100) if active_count else None

            median_min = median_or_none([p.salary_min for p in postings])
            median_max = median_or_none([p.salary_max for p in postings])

            existing = (
                db.query(DailySnapshot)
                .filter(
                    DailySnapshot.snapshot_date == snapshot_date,
                    DailySnapshot.role_category == role,
                )
                .first()
            )

            if existing:
                existing.active_postings = active_count
                existing.new_postings = new_count
                existing.median_salary_min = median_min
                existing.median_salary_max = median_max
                existing.remote_pct = remote_pct
            else:
                db.add(
                    DailySnapshot(
                        snapshot_date=snapshot_date,
                        role_category=role,
                        active_postings=active_count,
                        new_postings=new_count,
                        median_salary_min=median_min,
                        median_salary_max=median_max,
                        remote_pct=remote_pct,
                    )
                )

            logger.info(
                "%s: %d active, %d new, median $%s-$%s, %.0f%% remote",
                role, active_count, new_count,
                f"{median_min:,.0f}" if median_min else "?",
                f"{median_max:,.0f}" if median_max else "?",
                remote_pct or 0,
            )

        # Postings not seen in the last 14 days are probably closed/expired —
        # mark them inactive so they stop inflating "active postings" counts.
        stale_cutoff = datetime.utcnow() - timedelta(days=14)
        stale = (
            db.query(Posting)
            .filter(Posting.last_seen_at < stale_cutoff, Posting.is_active == True)  # noqa: E712
            .update({"is_active": False})
        )
        if stale:
            logger.info("Marked %d stale postings inactive (not seen in 14+ days)", stale)

        db.commit()
        logger.info("Aggregation complete for %s", snapshot_date)
    except Exception:
        db.rollback()
        logger.exception("Aggregation failed, rolled back")
        raise
    finally:
        db.close()


if __name__ == "__main__":
    run()
