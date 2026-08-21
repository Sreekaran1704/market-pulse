"""
Deletes postings older than a retention window, so the Render Postgres free
tier's storage doesn't fill up as daily ingestion keeps adding rows.

Run manually with: python -m scripts.prune_old_data
Run on a schedule via GitHub Actions (see .github/workflows/ingest.yml),
right after ingest + aggregate, so pruning always reflects the latest data.

"Older than 30 days" is based on posted_date (when the job was originally
listed), not when we first/last saw it. Postings with no posted_date (some
sources don't always provide one) are left alone since we can't judge their
age.

daily_snapshot and weekly_summary are untouched — they're small pre-aggregated
rollups, not raw data, and are what the dashboard's historical trend charts
read from.
"""

import logging
import sys
import os
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import SessionLocal
from app.models import Posting, PostingSkill

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

RETENTION_DAYS = 30


def run(retention_days: int = RETENTION_DAYS):
    cutoff = date.today() - timedelta(days=retention_days)
    db = SessionLocal()

    try:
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

        db.commit()
        logger.info(
            "Pruned %d postings (posted before %s) and %d associated skill rows",
            postings_deleted, cutoff, skills_deleted,
        )
    except Exception:
        db.rollback()
        logger.exception("Prune run failed, rolled back")
        raise
    finally:
        db.close()


if __name__ == "__main__":
    run()
