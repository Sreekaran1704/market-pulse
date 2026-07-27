"""
MCP server exposing Market Pulse's job-market analytics as tools, so an MCP
client (e.g. Claude Desktop) can query the same data the dashboard shows.

Reuses the query logic in app/queries.py — the same functions backing
app/routers/trends.py — so there is exactly one implementation of each
query. Each tool opens its own SessionLocal() session and closes it when
done, since this process has no FastAPI request lifecycle to hang a
get_db() dependency off of.

Two transports:
- stdio, for local Claude Desktop use:
      python -m app.mcp_server
- streamable HTTP, built by http_app() below and mounted at /mcp on the
  FastAPI app in app/main.py, for remote access over the internet.
"""

import os
import time
from collections import defaultdict, deque

from mcp.server.fastmcp import FastMCP
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app import queries
from app.database import SessionLocal

mcp = FastMCP("market-pulse")


@mcp.tool()
def get_salary_trends(role: str | None = None) -> dict:
    """Get the latest median salary range per job role, plus week-over-week
    change. Pass a role (e.g. "Data Analyst", "Data Scientist") to filter to
    a single role, or omit it to get all roles."""
    db = SessionLocal()
    try:
        return queries.salary_trends(db, role=role)
    finally:
        db.close()


@mcp.tool()
def get_skill_demand(role: str | None = None, days: int = 30) -> dict:
    """Get the most-mentioned skills across job postings first seen in the
    last N days, ranked by how many postings mention them. Pass a role to
    filter to postings in that role_category, or omit it for all roles."""
    db = SessionLocal()
    try:
        role_filter = [role] if role else None
        return queries.skill_demand(db, role=role_filter, days=days)
    finally:
        db.close()


@mcp.tool()
def get_hiring_velocity(days: int = 30) -> dict:
    """Get the daily active and new job-postings counts per role over the
    last N days — a time series showing whether hiring is speeding up or
    slowing down."""
    db = SessionLocal()
    try:
        return queries.hiring_velocity(db, days=days)
    finally:
        db.close()


@mcp.tool()
def get_top_companies(role: str | None = None, limit: int = 15) -> dict:
    """Get the companies with the most currently-active job postings. Pass a
    role to filter to that role_category, or omit it for all roles."""
    db = SessionLocal()
    try:
        role_filter = [role] if role else None
        return queries.top_companies(db, role=role_filter, limit=limit)
    finally:
        db.close()


@mcp.tool()
def get_weekly_summary() -> dict:
    """Get the most recent LLM-generated plain-English recap of how the job
    market moved this week."""
    db = SessionLocal()
    try:
        return queries.latest_weekly_summary(db)
    finally:
        db.close()


RATE_LIMIT_MAX_REQUESTS = 30
RATE_LIMIT_WINDOW_SECONDS = 60


class BearerAuthMiddleware:
    """Rejects HTTP MCP requests without a matching `Authorization: Bearer
    <MCP_API_KEY>` header. Wraps the mounted ASGI app rather than the tool
    functions, so stdio use (which has no HTTP request to authenticate) is
    unaffected. Fails closed: if MCP_API_KEY isn't set, every request is
    rejected rather than auth being silently disabled."""

    def __init__(self, app: ASGIApp, token: str | None):
        self.app = app
        self.token = token

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        provided = Headers(scope=scope).get("authorization", "")
        if not self.token or provided != f"Bearer {self.token}":
            response = JSONResponse({"error": "unauthorized"}, status_code=401)
            await response(scope, receive, send)
            return

        await self.app(scope, receive, send)


class RateLimitMiddleware:
    """Per-IP sliding-window rate limit for the HTTP MCP transport.

    In-memory only: counts reset on process restart and aren't shared across
    instances/workers. That's fine for this single-process portfolio
    deployment — it would need a shared store (e.g. Redis) to hold up under
    multiple instances/workers.
    """

    def __init__(
        self,
        app: ASGIApp,
        max_requests: int = RATE_LIMIT_MAX_REQUESTS,
        window_seconds: int = RATE_LIMIT_WINDOW_SECONDS,
    ):
        self.app = app
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        client = scope.get("client")
        key = client[0] if client else "unknown"
        now = time.monotonic()
        hits = self._hits[key]
        while hits and now - hits[0] > self.window_seconds:
            hits.popleft()

        if len(hits) >= self.max_requests:
            response = JSONResponse({"error": "rate limit exceeded"}, status_code=429)
            await response(scope, receive, send)
            return

        hits.append(now)
        await self.app(scope, receive, send)


def http_app() -> ASGIApp:
    """Build the streamable-HTTP ASGI app mounted at /mcp by app/main.py.

    streamable_http_path is set to "/" because the app returned here is
    itself mounted under /mcp in app/main.py — leaving the SDK's own "/mcp"
    default would make the reachable path /mcp/mcp.

    stateless_http is set to True so each request gets its own transport
    instead of sharing one mutable transport per Mcp-Session-Id. Without
    this, mcp==1.9.4's StreamableHTTPSessionManager mishandles concurrent
    requests on the same session — e.g. a client that fires tools/list,
    prompts/list, and resources/list back-to-back right after initialize
    (as mcp-remote and Claude Desktop do) gets spurious -32602 "invalid
    params" errors, because it's actually a jumbled JSON-RPC message rather
    than a real params problem. Reproduced locally against a bare FastMCP
    app with no auth/rate-limit wrapping, so it's an upstream concurrency
    bug, not something in our middleware — stateless mode sidesteps it.
    We don't need session-scoped state, server-initiated pushes, or
    resumability for these read-only query tools, so stateless is a clean
    fit, not a workaround with a downside here.

    Rate limiting wraps auth (outermost), so a flood of unauthenticated
    requests gets rate-limited by IP before any token comparison happens.
    """
    mcp.settings.streamable_http_path = "/"
    mcp.settings.stateless_http = True
    app: ASGIApp = mcp.streamable_http_app()
    app = BearerAuthMiddleware(app, token=os.getenv("MCP_API_KEY"))
    app = RateLimitMiddleware(app)
    return app


if __name__ == "__main__":
    mcp.run(transport="stdio")
