from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.database import init_db
from app.routers import trends, pages

app = FastAPI(
    title="Market Pulse",
    description="Live job market intelligence for Data Analyst / BI / Applied AI roles",
)

app.mount("/static", StaticFiles(directory="app/static"), name="static")
app.include_router(pages.router)
app.include_router(trends.router)


@app.on_event("startup")
def on_startup():
    # Creates tables if they don't exist yet. Safe no-op otherwise.
    # Real schema evolution should go through Alembic migrations, but this
    # keeps first-deploy setup to zero manual steps.
    init_db()


@app.get("/health")
def health():
    """Used by Railway/Render to confirm the service is alive."""
    return {"status": "ok"}
