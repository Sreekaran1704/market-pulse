from fastapi import APIRouter, Request, Depends
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
from sqlalchemy import func

from app.database import get_db
from app.models import Posting, DailySnapshot

router = APIRouter(tags=["pages"])
templates = Jinja2Templates(directory="app/templates")


@router.get("/")
def dashboard(request: Request, db: Session = Depends(get_db)):
    total_active = db.query(func.count(Posting.id)).filter(Posting.is_active == True).scalar()  # noqa: E712
    latest_date = db.query(func.max(DailySnapshot.snapshot_date)).scalar()

    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {
            "total_active": total_active or 0,
            "latest_date": latest_date.isoformat() if latest_date else "No data yet",
        },
    )


@router.get("/about")
def about(request: Request):
    return templates.TemplateResponse(request, "about.html", {})
