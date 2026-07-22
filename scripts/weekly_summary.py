"""
Generates a plain-English weekly market recap using an LLM (Groq API, free
tier, fast Llama models). Run once a week (see .github/workflows/ingest.yml)
after a full week of daily snapshots exists.

Design choice: we don't let the LLM see raw postings or invent numbers. We
compute the stats ourselves in Python (trustworthy, reproducible) and only
ask the LLM to phrase them well. This avoids hallucinated figures ending up
on a dashboard you're putting in front of recruiters.
"""

import json
import logging
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import SessionLocal
from app.models import DailySnapshot, WeeklySummary, Posting, Skill, PostingSkill
from sqlalchemy import func

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)


def compute_week_stats(db, week_start: date, week_end: date) -> dict:
    """Pure Python/SQL stat computation — no LLM involved. This is the
    ground truth the summary is required to stay faithful to."""

    start_snapshots = (
        db.query(DailySnapshot).filter(DailySnapshot.snapshot_date == week_start).all()
    )
    end_snapshots = (
        db.query(DailySnapshot).filter(DailySnapshot.snapshot_date == week_end).all()
    )
    start_by_role = {s.role_category: s for s in start_snapshots}
    end_by_role = {s.role_category: s for s in end_snapshots}

    role_changes = []
    for role, end_snap in end_by_role.items():
        start_snap = start_by_role.get(role)
        if start_snap and start_snap.active_postings:
            pct_change = (
                (end_snap.active_postings - start_snap.active_postings)
                / start_snap.active_postings
                * 100
            )
        else:
            pct_change = None
        role_changes.append({
            "role": role,
            "active_postings": end_snap.active_postings,
            "pct_change_week": round(pct_change, 1) if pct_change is not None else None,
            "median_salary_min": end_snap.median_salary_min,
            "median_salary_max": end_snap.median_salary_max,
            "remote_pct": round(end_snap.remote_pct, 1) if end_snap.remote_pct else None,
        })

    # Top skills across postings first seen in the last 7 days.
    top_skills = (
        db.query(Skill.name, func.count(PostingSkill.id).label("cnt"))
        .join(PostingSkill, PostingSkill.skill_id == Skill.id)
        .join(Posting, Posting.id == PostingSkill.posting_id)
        .filter(Posting.first_seen_at >= week_start, Posting.first_seen_at <= week_end)
        .group_by(Skill.name)
        .order_by(func.count(PostingSkill.id).desc())
        .limit(10)
        .all()
    )

    return {
        "week_start": week_start.isoformat(),
        "week_end": week_end.isoformat(),
        "role_changes": role_changes,
        "top_skills": [{"skill": name, "posting_count": cnt} for name, cnt in top_skills],
    }


def generate_summary_text(stats: dict) -> str:
    """Call Groq to phrase the pre-computed stats as a short recap.
    Falls back to a templated (non-LLM) summary if no API key is set or the
    call fails, so the pipeline never breaks the dashboard."""

    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        logger.warning("GROQ_API_KEY not set, using templated fallback summary")
        return _fallback_summary(stats)

    try:
        from groq import Groq
        client = Groq(api_key=api_key)

        prompt = (
"You are writing the weekly market signal for Market Pulse, a job-market "
            "intelligence dashboard for Data Analyst, BI, and Applied AI job seekers. "
            "Write 3-5 sentences of plain, direct English — no headers, no bullet points, "
            "no markdown formatting.\n\n"
            "Ground every claim strictly in the JSON data below. Do not invent, round "
            "dramatically, or infer numbers that aren't present. If a figure isn't in the "
            "data, don't mention it rather than guessing.\n\n"
            "Cover, in this order of priority:\n"
            "1. The most notable role-level movement (largest growth or decline in postings), "
            "named specifically with its percentage change.\n"
            "2. One or two concrete salary figures worth calling out (highest-paying role, "
            "or a notable week-over-week shift, if present in the data).\n"
            "3. The top 2-3 in-demand skills by posting count.\n\n"
            "Write like a sharp market analyst giving a quick briefing to a job seeker — "
            "confident and specific, not generic ('the market remains dynamic') and not "
            "hedged. If the data shows little meaningful movement, say that plainly instead "
            "of manufacturing a trend.\n\n"
            f"DATA:\n{json.dumps(stats, indent=2)}"
        )

        response = client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[{"role": "user", "content": prompt}],
            temperature=0.4,
            max_tokens=300,
        )
        return response.choices[0].message.content.strip()
    except Exception:
        logger.exception("Groq call failed, using templated fallback summary")
        return _fallback_summary(stats)


def _fallback_summary(stats: dict) -> str:
    """Deterministic, no-LLM summary so the feature degrades gracefully
    instead of leaving a blank space on the dashboard."""
    lines = []
    growing = [r for r in stats["role_changes"] if (r["pct_change_week"] or 0) > 0]
    growing.sort(key=lambda r: r["pct_change_week"], reverse=True)
    if growing:
        top = growing[0]
        lines.append(f"{top['role']} postings grew {top['pct_change_week']}% this week.")
    if stats["top_skills"]:
        skills_str = ", ".join(s["skill"] for s in stats["top_skills"][:3])
        lines.append(f"Most in-demand skills this week: {skills_str}.")
    return " ".join(lines) if lines else "Not enough data yet to summarize this week."


def run():
    db = SessionLocal()
    try:
        today = date.today()
        week_start = today - timedelta(days=7)

        stats = compute_week_stats(db, week_start, today)

        existing = db.query(WeeklySummary).filter(WeeklySummary.week_start == week_start).first()
        summary_text = generate_summary_text(stats)

        if existing:
            existing.summary_text = summary_text
            existing.stats_json = json.dumps(stats)
        else:
            db.add(WeeklySummary(
                week_start=week_start,
                summary_text=summary_text,
                stats_json=json.dumps(stats),
            ))

        db.commit()
        logger.info("Weekly summary generated for week starting %s", week_start)
        logger.info("Summary: %s", summary_text)
    except Exception:
        db.rollback()
        logger.exception("Weekly summary generation failed")
        raise
    finally:
        db.close()


if __name__ == "__main__":
    run()
