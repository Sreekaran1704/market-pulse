"""
Daily ingestion entry point.

Run manually with: python -m scripts.ingest
Run on a schedule via GitHub Actions (see .github/workflows/ingest.yml) so
the dashboard has fresh data without you needing to keep a machine running.

What it does:
1. Pull raw postings from each configured source (Adzuna, RemoteOK).
2. Classify each into a role_category + seniority + extracted skills.
3. Upsert into the postings table (insert new, update last_seen_at on
   postings we've already seen, so we can distinguish "still active" from
   "gone" later without treating every run as all-new data).
4. Log a summary so GitHub Actions logs are useful for debugging failed runs.
"""

import logging
import sys
import os
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import SessionLocal, init_db
from app.models import Posting, Skill, PostingSkill
from app.taxonomy import extract_skills, classify_role, classify_seniority, skill_category
from app.sources import adzuna, remoteok

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


def get_or_create_skill(db, name: str) -> Skill:
    skill = db.query(Skill).filter(Skill.name == name).first()
    if skill is None:
        skill = Skill(name=name, category=skill_category(name))
        db.add(skill)
        db.flush()  # get skill.id without committing the whole transaction
    return skill


def upsert_posting(db, raw: dict) -> tuple[Posting, bool]:
    """Insert a new posting or refresh last_seen_at on an existing one.
    Returns (posting, is_new)."""
    existing = (
        db.query(Posting)
        .filter(Posting.source == raw["source"], Posting.external_id == raw["external_id"])
        .first()
    )

    role_category = classify_role(raw["title"])
    seniority = classify_seniority(raw["title"])

    if existing:
        existing.last_seen_at = datetime.utcnow()
        existing.is_active = True
        # Refresh fields that can change between pulls (salary gets added later, etc.)
        if raw.get("salary_min") and not existing.salary_min:
            existing.salary_min = raw["salary_min"]
        if raw.get("salary_max") and not existing.salary_max:
            existing.salary_max = raw["salary_max"]
        return existing, False

    posting = Posting(
        source=raw["source"],
        external_id=raw["external_id"],
        title=raw["title"],
        company=raw.get("company"),
        location_raw=raw.get("location_raw"),
        location_city=raw.get("location_city"),
        location_state=raw.get("location_state"),
        is_remote=raw.get("is_remote", False),
        role_category=role_category,
        seniority=seniority,
        salary_min=raw.get("salary_min"),
        salary_max=raw.get("salary_max"),
        salary_is_predicted=raw.get("salary_is_predicted", False),
        description_raw=raw.get("description_raw"),
        url=raw.get("url"),
        posted_date=raw.get("posted_date"),
    )
    db.add(posting)
    db.flush()  # get posting.id for the skills join rows below

    skill_names = extract_skills(f"{raw['title']} {raw.get('description_raw', '')}")
    for skill_name in set(skill_names):
        skill = get_or_create_skill(db, skill_name)
        db.add(PostingSkill(posting_id=posting.id, skill_id=skill.id))

    return posting, True


def run():
    logger.info("Starting ingestion run")
    init_db()
    db = SessionLocal()

    total_new = 0
    total_seen = 0

    sources = []
    try:
        sources.append(("adzuna", adzuna.fetch_postings()))
    except RuntimeError as e:
        logger.warning("Skipping Adzuna: %s", e)

    sources.append(("remoteok", remoteok.fetch_postings()))

    try:
        for source_name, raw_postings in sources:
            new_count = 0
            for raw in raw_postings:
                if not raw.get("title") or not raw.get("external_id"):
                    continue  # skip malformed entries rather than crash the run
                _, is_new = upsert_posting(db, raw)
                if is_new:
                    new_count += 1
                total_seen += 1
            db.commit()
            total_new += new_count
            logger.info("%s: %d new postings (of %d fetched)", source_name, new_count, len(raw_postings))
    except Exception:
        db.rollback()
        logger.exception("Ingestion run failed, rolled back")
        raise
    finally:
        db.close()

    logger.info("Ingestion complete: %d new, %d total seen", total_new, total_seen)


if __name__ == "__main__":
    run()
