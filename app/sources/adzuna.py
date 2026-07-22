"""
Adzuna API client.

Docs: https://developer.adzuna.com/ (register for a free app_id + app_key)
Free tier has generous but real rate limits — we page conservatively and
sleep between requests. This module returns a list of plain dicts in our
own normalized shape; app/ingest.py is responsible for turning those into
Posting rows.
"""

import os
import time
import logging
from datetime import datetime, date

import requests

logger = logging.getLogger(__name__)

BASE_URL = "https://api.adzuna.com/v1/api/jobs"

# Search terms we run against Adzuna per ingestion cycle. Kept broad-ish;
# app/taxonomy.classify_role() does the fine-grained bucketing afterward so
# we don't miss postings that are relevant but titled unusually.
SEARCH_QUERIES = [
    "data analyst",
    "business analyst",
    "analytics engineer",
    "business intelligence developer",
    "data scientist",
    "machine learning engineer",
    "applied ai",
]

RESULTS_PER_PAGE = 50
MAX_PAGES_PER_QUERY = 4  # 4 * 50 = up to 200 results per query per run


def _get_credentials():
    app_id = os.getenv("ADZUNA_APP_ID")
    app_key = os.getenv("ADZUNA_APP_KEY")
    if not app_id or not app_key:
        raise RuntimeError(
            "ADZUNA_APP_ID / ADZUNA_APP_KEY not set. Register at "
            "https://developer.adzuna.com/ and add them to your .env file."
        )
    return app_id, app_key


def fetch_postings(country: str = "us") -> list[dict]:
    """
    Pull postings for every query in SEARCH_QUERIES, across paginated results,
    and return them normalized. Network/API errors on one query are logged
    and skipped rather than aborting the whole run — a partial daily pull
    beats no pull.
    """
    app_id, app_key = _get_credentials()
    all_postings = []

    for query in SEARCH_QUERIES:
        for page in range(1, MAX_PAGES_PER_QUERY + 1):
            url = f"{BASE_URL}/{country}/search/{page}"
            params = {
                "app_id": app_id,
                "app_key": app_key,
                "results_per_page": RESULTS_PER_PAGE,
                "what": query,
                "content-type": "application/json",
            }
            try:
                resp = requests.get(url, params=params, timeout=20)
                resp.raise_for_status()
                data = resp.json()
            except requests.RequestException as e:
                logger.warning("Adzuna request failed (query=%r page=%d): %s", query, page, e)
                break  # stop paging this query, move to the next

            results = data.get("results", [])
            if not results:
                break  # no more pages for this query

            for job in results:
                all_postings.append(_normalize(job))

            time.sleep(0.5)  # be polite to the free tier's rate limit

    logger.info("Adzuna: fetched %d raw postings across %d queries", len(all_postings), len(SEARCH_QUERIES))
    return all_postings


def _normalize(job: dict) -> dict:
    """Map an Adzuna API job object to our internal normalized posting shape."""
    location = job.get("location", {})
    location_parts = location.get("area", [])  # e.g. ["US", "California", "San Francisco"]
    city = location_parts[-1] if len(location_parts) >= 2 else None
    state = location_parts[-2] if len(location_parts) >= 3 else None

    posted_str = job.get("created")  # ISO datetime string
    posted_date = None
    if posted_str:
        try:
            posted_date = datetime.fromisoformat(posted_str.replace("Z", "+00:00")).date()
        except ValueError:
            posted_date = None

    description = job.get("description", "")
    title = job.get("title", "")

    return {
        "source": "adzuna",
        "external_id": str(job.get("id")),
        "title": title,
        "company": (job.get("company") or {}).get("display_name"),
        "location_raw": location.get("display_name"),
        "location_city": city,
        "location_state": state,
        "is_remote": "remote" in (location.get("display_name") or "").lower()
        or "remote" in title.lower(),
        "salary_min": job.get("salary_min"),
        "salary_max": job.get("salary_max"),
        "salary_is_predicted": str(job.get("salary_is_predicted", "0")) == "1",
        "description_raw": description,
        "url": job.get("redirect_url"),
        "posted_date": posted_date,
    }
