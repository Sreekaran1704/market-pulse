"""
Deletes old data so the Neon free tier's storage doesn't fill up as daily
ingestion keeps adding rows.

Run manually with: python -m scripts.prune_old_data
Run on a schedule via GitHub Actions (see .github/workflows/ingest.yml),
right after ingest + aggregate, so pruning always reflects the latest data.

Two things get pruned, on different clocks:
- postings: "older than 30 days" is based on posted_date (when the job was
  originally listed), not when we first/last saw it. Postings with no
  posted_date (some sources don't always provide one) are left alone since
  we can't judge their age.
- weekly_summary: only the most recent week's recap is ever read (see
  queries.latest_weekly_summary / GET /api/trends/weekly-summary), so once a
  summary's week has passed it's dead weight — pruned after 14 days.

daily_snapshot is untouched — it's the small pre-aggregated rollup the
dashboard's historical trend charts read from, and stays cheap even as it
grows (one row per role_category per day).
"""

import logging
import sys
import os
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import SessionLocal
from app.models import Posting, PostingSkill, WeeklySummary

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

POSTING_RETENTION_DAYS = 30
WEEKLY_SUMMARY_RETENTION_DAYS = 14


def prune_postings(db, retention_days: int = POSTING_RETENTION_DAYS):
    cutoff = date.today() - timedelta(days=retention_days)

    stale_ids = [
        row.id
        for row in db.query(Posting.id)
        .filter(Posting.posted_date.isnot(None), Posting.posted_date < cutoff)
        .all()
    ]

    if not stale_ids:
        logger.info("No postings older than %s (posted_date < %d days ago)", cutoff, retention_days)
        return

    # No DB-level ON DELETE CASCADE on posting_skills.posting_id, so the
    # join rows have to go first or the FK constraint blocks the delete.
    skills_deleted = (
        db.query(PostingSkill)
        .filter(PostingSkill.posting_id.in_(stale_ids))
        .delete(synchronize_session=False)
    )
    postings_deleted = (
        db.query(Posting)
        .filter(Posting.id.in_(stale_ids))
        .delete(synchronize_session=False)
    )

    logger.info(
        "Pruned %d postings (posted before %s) and %d associated skill rows",
        postings_deleted, cutoff, skills_deleted,
    )


def prune_weekly_summaries(db, retention_days: int = WEEKLY_SUMMARY_RETENTION_DAYS):
    cutoff = date.today() - timedelta(days=retention_days)

    deleted = (
        db.query(WeeklySummary)
        .filter(WeeklySummary.week_start < cutoff)
        .delete(synchronize_session=False)
    )

    if deleted:
        logger.info("Pruned %d weekly summaries (week_start before %s)", deleted, cutoff)
    else:
        logger.info("No weekly summaries older than %s", cutoff)


def run():
    db = SessionLocal()
    try:
        prune_postings(db)
        prune_weekly_summaries(db)
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("Prune run failed, rolled back")
        raise
    finally:
        db.close()


if __name__ == "__main__":
    run()
