from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import FastAPI

from app.database import init_db
from app.mcp_server import http_app as mcp_http_app
from app.mcp_server import mcp as mcp_server
from app.routers import trends, pages


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Creates tables if they don't exist yet. Safe no-op otherwise.
    # Real schema evolution should go through Alembic migrations, but this
    # keeps first-deploy setup to zero manual steps.
    init_db()

    async with AsyncExitStack() as stack:
        # The mounted MCP streamable-HTTP app manages its own session
        # lifecycle; Starlette doesn't forward lifespan events into mounted
        # sub-apps, so it has to be entered here explicitly or the /mcp
        # session manager never starts.
        await stack.enter_async_context(mcp_server.session_manager.run())
        yield


app = FastAPI(
    title="Market Pulse",
    description="Live job market intelligence for Data Analyst / BI / Applied AI roles",
    lifespan=lifespan,
)

app.include_router(pages.router)
app.include_router(trends.router)
app.mount("/mcp", mcp_http_app())


@app.get("/health")
def health():
    """Used by Railway/Render to confirm the service is alive."""
    return {"status": "ok"}
