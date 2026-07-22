"""
Database schema for Market Pulse.

Design notes:
- `postings` is the raw-ish deduplicated table: one row per unique job ad we've
  ever seen, keyed by a source-specific external ID so re-ingesting the same
  ad twice (e.g. daily Adzuna pulls) updates it instead of duplicating it.
- `posting_skills` is a normalized many-to-many so we can query "how many
  postings mention SQL this week" without scanning free text every time.
- `daily_snapshot` stores pre-aggregated daily counts per role_category so the
  dashboard's trend charts are fast reads instead of live GROUP BY over the
  full postings table as it grows.
- `weekly_summary` stores the LLM-generated plain-English recap so it's
  generated once a week (cheap) and served many times (fast, free).
"""

from datetime import datetime, date

from sqlalchemy import (
    Column,
    Integer,
    String,
    Float,
    Text,
    DateTime,
    Date,
    Boolean,
    ForeignKey,
    UniqueConstraint,
    Index,
)
from sqlalchemy.orm import relationship, declarative_base

Base = declarative_base()


class Posting(Base):
    __tablename__ = "postings"

    id = Column(Integer, primary_key=True)

    # Where this posting came from and its ID in that source's system.
    # (source, external_id) uniquely identifies a posting so re-ingestion
    # upserts rather than duplicates.
    source = Column(String(50), nullable=False)  # "adzuna", "remoteok", "usajobs", etc.
    external_id = Column(String(255), nullable=False)

    title = Column(String(500), nullable=False)
    company = Column(String(300), nullable=True, index=True)
    location_raw = Column(String(300), nullable=True)
    location_city = Column(String(150), nullable=True, index=True)
    location_state = Column(String(50), nullable=True, index=True)
    is_remote = Column(Boolean, default=False, index=True)

    # Normalized role bucket, e.g. "Data Analyst", "BI Developer",
    # "Analytics Engineer", "Applied AI", "Data Scientist", "Other".
    # Assigned by our classifier in scripts/classify.py, not the source API.
    role_category = Column(String(100), nullable=True, index=True)
    seniority = Column(String(50), nullable=True)  # "entry", "mid", "senior", "unknown"

    salary_min = Column(Float, nullable=True)
    salary_max = Column(Float, nullable=True)
    salary_currency = Column(String(10), default="USD")
    salary_is_predicted = Column(Boolean, default=False)  # Adzuna sometimes estimates

    description_raw = Column(Text, nullable=True)
    url = Column(String(1000), nullable=True)

    posted_date = Column(Date, nullable=True, index=True)
    first_seen_at = Column(DateTime, default=datetime.utcnow)
    last_seen_at = Column(DateTime, default=datetime.utcnow)  # bumped on re-ingest
    is_active = Column(Boolean, default=True)  # flip False if it disappears from source

    skills = relationship("PostingSkill", back_populates="posting", cascade="all, delete-orphan")

    __table_args__ = (
        UniqueConstraint("source", "external_id", name="uq_source_external_id"),
        Index("ix_postings_role_date", "role_category", "posted_date"),
    )


class Skill(Base):
    __tablename__ = "skills"

    id = Column(Integer, primary_key=True)
    name = Column(String(100), unique=True, nullable=False, index=True)
    category = Column(String(50), nullable=True)  # "language", "tool", "cloud", "concept"

    postings = relationship("PostingSkill", back_populates="skill")


class PostingSkill(Base):
    """Many-to-many join between postings and skills extracted from their text."""

    __tablename__ = "posting_skills"

    id = Column(Integer, primary_key=True)
    posting_id = Column(Integer, ForeignKey("postings.id"), nullable=False)
    skill_id = Column(Integer, ForeignKey("skills.id"), nullable=False)

    posting = relationship("Posting", back_populates="skills")
    skill = relationship("Skill", back_populates="postings")

    __table_args__ = (UniqueConstraint("posting_id", "skill_id", name="uq_posting_skill"),)


class DailySnapshot(Base):
    """
    Pre-aggregated daily rollup per role_category, so trend charts read this
    small table instead of aggregating the full postings table on every request.
    Populated by scripts/aggregate.py, run right after each day's ingestion.
    """

    __tablename__ = "daily_snapshot"

    id = Column(Integer, primary_key=True)
    snapshot_date = Column(Date, nullable=False, index=True)
    role_category = Column(String(100), nullable=False, index=True)

    active_postings = Column(Integer, default=0)
    new_postings = Column(Integer, default=0)
    median_salary_min = Column(Float, nullable=True)
    median_salary_max = Column(Float, nullable=True)
    remote_pct = Column(Float, nullable=True)

    __table_args__ = (
        UniqueConstraint("snapshot_date", "role_category", name="uq_snapshot_date_role"),
    )


class WeeklySummary(Base):
    """LLM-generated plain-English recap of the week's market movement."""

    __tablename__ = "weekly_summary"

    id = Column(Integer, primary_key=True)
    week_start = Column(Date, nullable=False, unique=True, index=True)
    summary_text = Column(Text, nullable=False)
    generated_at = Column(DateTime, default=datetime.utcnow)
    # Store the raw stats used, so the summary is auditable/reproducible.
    stats_json = Column(Text, nullable=True)
