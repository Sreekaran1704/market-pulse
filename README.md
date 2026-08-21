# Market Pulse

Live job market intelligence for Data Analyst, BI Developer, Analytics Engineer, and Applied AI roles — built to answer a real question during my own job search: which roles and skills are actually in demand, right now?

**Live demo:** https://market-pulse-tp0p.onrender.com

## What it does

- Pulls real job postings daily from free public APIs (Adzuna, RemoteOK)
- Classifies each posting by role category, seniority, and mentioned skills/tools
- Pre-aggregates daily snapshots for fast dashboard queries
- Generates a weekly plain-English market recap using an LLM — grounded strictly in numbers computed in Python, never hallucinated
- Serves everything through a live, interactive dashboard (FastAPI + Jinja2 + Chart.js)

## Stack

Python · FastAPI · PostgreSQL · SQLAlchemy · Chart.js · Docker · GitHub Actions (scheduled ingestion) · Groq/Llama 3.3 (weekly summary)

## Local development

```bash
cp .env.example .env
# fill in ADZUNA_APP_ID / ADZUNA_APP_KEY (https://developer.adzuna.com) and
# optionally GROQ_API_KEY (https://console.groq.com) in .env

docker compose up --build
```

Dashboard runs at http://localhost:8000

To manually run a data pull locally:

```bash
docker compose exec web python -m scripts.ingest
docker compose exec web python -m scripts.aggregate
docker compose exec web python -m scripts.weekly_summary
```

## MCP server

The same analytics that power the dashboard are also exposed as an [MCP](https://modelcontextprotocol.io) server (`app/mcp_server.py`), so any MCP-compatible AI client (e.g. Claude Desktop) can query the job market data directly in conversation. It reuses the exact query functions in `app/queries.py` that back the `/api/trends/*` routes — no duplicated logic — and opens/closes its own DB session per tool call.

Tools exposed:

- `get_salary_trends(role)` — latest median salary range per role + week-over-week change
- `get_skill_demand(role, days)` — most-mentioned skills in recent postings
- `get_hiring_velocity(days)` — daily active/new postings per role over time
- `get_top_companies(role, limit)` — companies with the most active postings
- `get_weekly_summary()` — latest LLM-generated weekly market recap

Run it directly (stdio transport):

```bash
python -m app.mcp_server
```

To try it locally with Claude Desktop, add it to `claude_desktop_config.json` (Settings → Developer → Edit Config), pointing at this repo's Python and a `DATABASE_URL` that's reachable from wherever Claude Desktop runs the process:

```json
{
  "mcpServers": {
    "market-pulse": {
      "command": "/path/to/market-pulse/venv/bin/python",
      "args": ["/path/to/market-pulse/app/mcp_server.py"],
      "env": {
        "DATABASE_URL": "postgresql://postgres:postgres@localhost:5432/market_pulse",
        "PYTHONPATH": "/path/to/market-pulse"
      }
    }
  }
}
```

Restart Claude Desktop and the tools above will show up as available in a new conversation.

### Remote access (streamable HTTP)

The same tools are also reachable remotely, over HTTP, at `https://market-pulse-tp0p.onrender.com/mcp` — no local Python setup needed. This is the same FastAPI app already deployed on Render (`app/main.py`), with the MCP server mounted at `/mcp` alongside the dashboard.

It's protected by a bearer token: requests need `Authorization: Bearer <MCP_API_KEY>`, checked against the `MCP_API_KEY` env var set on the Render service. Requests without a valid token get `401`. It's also rate-limited to 30 requests/minute per IP — further requests get `429` until the window rolls over.

Claude Desktop can't connect to this directly with a plain `url` + `headers` entry: its config file only validates stdio-style server entries (`command`/`args`), and a bare `url` field gets silently dropped. Its Settings → Connectors UI does support remote servers, but only OAuth-based ones — this server isn't one, since it uses static bearer-token auth rather than running its own OAuth authorization server.

The working approach is [`mcp-remote`](https://www.npmjs.com/package/mcp-remote), a community stdio↔HTTP bridge: it looks like a normal local stdio server to Claude Desktop, but proxies requests to the remote HTTP endpoint with your bearer token attached. Requires Node/npx (`brew install node` if you don't have it):

```json
{
  "mcpServers": {
    "market-pulse-remote": {
      "command": "npx",
      "args": [
        "-y",
        "mcp-remote",
        "https://market-pulse-tp0p.onrender.com/mcp",
        "--header",
        "Authorization: Bearer <your-token>"
      ]
    }
  }
}
```

Swap in your own token.

## Deployment (Render app + Neon Postgres)

Database is [Neon](https://neon.tech) (Postgres), not the deploy platform's own database — Render's free Postgres tier expires 30 days after creation, so we host the app on Render but keep the actual data on Neon's free tier instead.

1. Create a Neon project (`neonctl init` or the console) and grab its connection string — this is your `DATABASE_URL`.
2. Deploy this repo as a Docker service on Render or Railway (Dockerfile is at the repo root).
3. Set env vars on that service: `DATABASE_URL` (the Neon connection string), `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, `GROQ_API_KEY` (optional), and `MCP_API_KEY` (required for the remote `/mcp` endpoint — see [Remote access](#remote-access-streamable-http) above; not needed by the ingestion pipeline, so it doesn't go in step 4 below).
4. In GitHub repo settings → Secrets → Actions, add the same `DATABASE_URL` (Neon), `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, `GROQ_API_KEY` so the daily ingestion workflow (`.github/workflows/ingest.yml`) writes to the same Neon database the app reads from.
5. Trigger the "Daily Ingestion" workflow manually once (Actions tab → Run workflow) to seed initial data instead of waiting for the next scheduled run.

## Project structure

```
app/
  main.py          FastAPI app entry point
  models.py        SQLAlchemy schema
  database.py      DB session management
  queries.py       Shared analytics query functions (used by routers + MCP server)
  mcp_server.py    MCP server exposing the same analytics as tools
  taxonomy.py      Skill/role classification logic
  sources/         API clients (Adzuna, RemoteOK)
  routers/         API + page routes
  templates/       Dashboard HTML (Jinja2)
scripts/
  ingest.py            Daily data pull + upsert
  aggregate.py         Builds daily snapshot rollups
  weekly_summary.py    LLM-generated weekly recap
.github/workflows/
  ingest.yml       Scheduled daily pipeline run
```
