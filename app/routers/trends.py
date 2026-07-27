"""
JSON API endpoints powering the dashboard's charts. Kept separate from the
page-rendering routes (app/routers/pages.py) so the same data can later be
reused by e.g. a mobile client or a public API without touching HTML code.

The actual query logic lives in app/queries.py so it can also be reused by
the MCP server (app/mcp_server.py) without duplication.
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app import queries
from app.database import get_db

router = APIRouter(prefix="/api/trends", tags=["trends"])


@router.get("/hiring-velocity")
def hiring_velocity(days: int = Query(30, le=180), db: Session = Depends(get_db)):
    return queries.hiring_velocity(db, days=days)


@router.get("/salary")
def salary_trends(role: str | None = None, db: Session = Depends(get_db)):
    return queries.salary_trends(db, role=role)


@router.get("/skills")
def skill_demand(role: list[str] | None = Query(None), days: int = Query(30, le=180), db: Session = Depends(get_db)):
    return queries.skill_demand(db, role=role, days=days)


@router.get("/weekly-summary")
def latest_weekly_summary(db: Session = Depends(get_db)):
    return queries.latest_weekly_summary(db)


@router.get("/companies")
def top_companies(role: list[str] | None = Query(None), limit: int = Query(15, le=50), db: Session = Depends(get_db)):
    return queries.top_companies(db, role=role, limit=limit)
