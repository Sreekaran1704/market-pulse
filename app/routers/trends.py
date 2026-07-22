"""
JSON API endpoints powering the dashboard's charts. Kept separate from the
page-rendering routes (app/routers/pages.py) so the same data can later be
reused by e.g. a mobile client or a public API without touching HTML code.
"""

from datetime import date, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import DailySnapshot, Posting, Skill, PostingSkill, WeeklySummary

router = APIRouter(prefix="/api/trends", tags=["trends"])


@router.get("/hiring-velocity")
def hiring_velocity(days: int = Query(30, le=180), db: Session = Depends(get_db)):
    """Daily active-postings count per role over the last N days, shaped for
    a multi-line Chart.js time series."""
    cutoff = date.today() - timedelta(days=days)
    rows = (
        db.query(DailySnapshot)
        .filter(DailySnapshot.snapshot_date >= cutoff)
        .order_by(DailySnapshot.snapshot_date)
        .all()
    )

    by_role: dict[str, list[dict]] = {}
    for row in rows:
        by_role.setdefault(row.role_category, []).append({
            "date": row.snapshot_date.isoformat(),
            "active_postings": row.active_postings,
            "new_postings": row.new_postings,
        })
    return {"days": days, "series": by_role}


@router.get("/salary")
def salary_trends(role: str | None = None, db: Session = Depends(get_db)):
    """Latest median salary range per role, plus a simple week-over-week
    delta for the headline stat cards."""
    latest_date = db.query(func.max(DailySnapshot.snapshot_date)).scalar()
    if not latest_date:
        return {"roles": []}

    week_ago = latest_date - timedelta(days=7)

    query = db.query(DailySnapshot).filter(DailySnapshot.snapshot_date == latest_date)
    if role:
        query = query.filter(DailySnapshot.role_category == role)
    latest_rows = query.all()

    prior_rows = {
        r.role_category: r
        for r in db.query(DailySnapshot).filter(DailySnapshot.snapshot_date == week_ago).all()
    }

    results = []
    for row in latest_rows:
        prior = prior_rows.get(row.role_category)
        delta_pct = None
        if prior and prior.median_salary_max and row.median_salary_max:
            delta_pct = round(
                (row.median_salary_max - prior.median_salary_max) / prior.median_salary_max * 100, 1
            )
        results.append({
            "role": row.role_category,
            "median_salary_min": row.median_salary_min,
            "median_salary_max": row.median_salary_max,
            "week_over_week_pct": delta_pct,
            "remote_pct": row.remote_pct,
            "active_postings": row.active_postings,
        })
    return {"as_of": latest_date.isoformat(), "roles": results}


@router.get("/skills")
def skill_demand(role: list[str] | None = Query(None), days: int = Query(30, le=180), db: Session = Depends(get_db)):
    """Most-mentioned skills across postings first seen in the last N days,
    optionally filtered to one or more role_categories. Powers the
    skill-demand bar chart / word-cloud-style view."""
    cutoff = date.today() - timedelta(days=days)

    query = (
        db.query(Skill.name, Skill.category, func.count(PostingSkill.id).label("cnt"))
        .join(PostingSkill, PostingSkill.skill_id == Skill.id)
        .join(Posting, Posting.id == PostingSkill.posting_id)
        .filter(Posting.first_seen_at >= cutoff)
    )
    if role:
        query = query.filter(Posting.role_category.in_(role))

    rows = (
        query.group_by(Skill.name, Skill.category)
        .order_by(func.count(PostingSkill.id).desc())
        .limit(20)
        .all()
    )
    return {
        "days": days,
        "role": role,
        "skills": [{"name": n, "category": c, "posting_count": cnt} for n, c, cnt in rows],
    }


@router.get("/weekly-summary")
def latest_weekly_summary(db: Session = Depends(get_db)):
    summary = db.query(WeeklySummary).order_by(WeeklySummary.week_start.desc()).first()
    if not summary:
        return {"summary": None}
    return {
        "week_start": summary.week_start.isoformat(),
        "summary": summary.summary_text,
        "generated_at": summary.generated_at.isoformat(),
    }


@router.get("/companies")
def top_companies(role: list[str] | None = Query(None), limit: int = Query(15, le=50), db: Session = Depends(get_db)):
    """Companies with the most active postings — a simple, useful table for
    job seekers, and easy proof the pipeline captured real employer data."""
    query = db.query(
        Posting.company, func.count(Posting.id).label("cnt")
    ).filter(Posting.is_active == True, Posting.company.isnot(None))  # noqa: E712

    if role:
        query = query.filter(Posting.role_category.in_(role))

    rows = (
        query.group_by(Posting.company)
        .order_by(func.count(Posting.id).desc())
        .limit(limit)
        .all()
    )
    return {"companies": [{"name": c, "active_postings": cnt} for c, cnt in rows]}
