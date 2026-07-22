# Market Pulse

Live job market intelligence for Data Analyst, BI Developer, Analytics Engineer, and Applied AI roles — built to answer a real question during my own job search: which roles and skills are actually in demand, right now?

**Live demo:** _(add your deployed URL here once live)_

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

## Deployment (Railway or Render)

1. Create a new project, attach a PostgreSQL database — the platform sets `DATABASE_URL` automatically.
2. Deploy this repo as a Docker service (Dockerfile is at the repo root).
3. Set env vars: `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, `GROQ_API_KEY` (optional).
4. In GitHub repo settings → Secrets → Actions, add `DATABASE_URL`, `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, `GROQ_API_KEY` so the daily ingestion workflow (`.github/workflows/ingest.yml`) can write to the same production database.
5. Trigger the "Daily Ingestion" workflow manually once (Actions tab → Run workflow) to seed initial data instead of waiting for the next scheduled run.

## Project structure

```
app/
  main.py          FastAPI app entry point
  models.py        SQLAlchemy schema
  database.py      DB session management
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
