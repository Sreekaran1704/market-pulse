"""
RemoteOK client — free, public, no API key required.

Endpoint: https://remoteok.com/api
Returns a JSON array where element [0] is metadata (not a job), and every
subsequent element is a job posting. We filter client-side to postings whose
title/tags look relevant to our tracked roles, since RemoteOK covers all of
tech, not just data/analytics.

Used as (a) a zero-setup source to get the pipeline working before Adzuna
credentials are approved, and (b) an ongoing supplement for remote-specific
listings, which Adzuna sometimes under-represents.
"""

import logging
from datetime import datetime, date

import requests

logger = logging.getLogger(__name__)

API_URL = "https://remoteok.com/api"

# Client-side relevance filter — RemoteOK has no query params, it returns
# everything, so we keep postings whose title matches any of these.
RELEVANT_TITLE_KEYWORDS = [
    "data analyst",
    "business analyst",
    "analytics engineer",
    "business intelligence",
    "data scientist",
    "machine learning",
    "ml engineer",
    "ai engineer",
    "data engineer",
]

# RemoteOK blocks the default python-requests user agent on some deployments;
# identify as a normal browser-ish client to avoid getting silently blocked.
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; MarketPulseBot/1.0; +https://github.com/)"}


def fetch_postings() -> list[dict]:
    try:
        resp = requests.get(API_URL, headers=HEADERS, timeout=20)
        resp.raise_for_status()
        data = resp.json()
    except requests.RequestException as e:
        logger.warning("RemoteOK request failed: %s", e)
        return []
    except ValueError as e:
        logger.warning("RemoteOK returned non-JSON response: %s", e)
        return []

    if not data or not isinstance(data, list):
        return []

    # First element is a legal/metadata notice, not a job — skip it.
    jobs = data[1:]

    normalized = []
    for job in jobs:
        title = (job.get("position") or job.get("title") or "")
        if not _is_relevant(title, job.get("tags", [])):
            continue
        normalized.append(_normalize(job))

    logger.info("RemoteOK: fetched %d relevant postings out of %d total", len(normalized), len(jobs))
    return normalized


def _is_relevant(title: str, tags: list) -> bool:
    haystack = title.lower() + " " + " ".join(t.lower() for t in (tags or []))
    return any(kw in haystack for kw in RELEVANT_TITLE_KEYWORDS)


def _normalize(job: dict) -> dict:
    epoch = job.get("epoch")
    posted_date = None
    if epoch:
        try:
            posted_date = datetime.utcfromtimestamp(int(epoch)).date()
        except (ValueError, TypeError):
            posted_date = None

    salary_min = job.get("salary_min")
    salary_max = job.get("salary_max")

    return {
        "source": "remoteok",
        "external_id": str(job.get("id") or job.get("slug")),
        "title": job.get("position") or job.get("title") or "",
        "company": job.get("company"),
        "location_raw": job.get("location") or "Remote",
        "location_city": None,
        "location_state": None,
        "is_remote": True,  # RemoteOK is remote-only by definition
        "salary_min": float(salary_min) if salary_min else None,
        "salary_max": float(salary_max) if salary_max else None,
        "salary_is_predicted": False,
        "description_raw": job.get("description", ""),
        "url": job.get("url") or job.get("apply_url"),
        "posted_date": posted_date,
    }
