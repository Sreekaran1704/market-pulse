"""
Keyword taxonomies used to classify raw job postings into structured fields.

Kept as plain Python dicts/lists (not DB rows) because they're static,
version-controlled, and easy to tune by editing code + redeploying — no
migration needed when you add a new skill or role pattern.
"""

import re

# --- Skills we track, grouped by category -----------------------------------
# Keys are canonical display names; values are regex-safe alt spellings to
# match in free text. Matching is case-insensitive word-boundary search.
SKILL_TAXONOMY = {
    "language": {
        "SQL": ["sql", "t-sql", "pl/sql", "postgresql", "mysql"],
        "Python": ["python"],
        "R": [r"\br\b(?=.*(stat|data|analy))"],  # 'R' is noisy; require context word nearby
        "Java": ["java(?!script)"],
        "Scala": ["scala"],
    },
    "tool": {
        "Tableau": ["tableau"],
        "Power BI": ["power ?bi"],
        "Excel": ["excel", "vlookup", "pivot table"],
        "Looker": ["looker"],
        "dbt": [r"\bdbt\b"],
        "Airflow": ["airflow"],
        "Git": [r"\bgit\b", "github", "gitlab"],
    },
    "cloud": {
        "AWS": ["aws", "amazon web services", "redshift", "s3\\b"],
        "Azure": ["azure"],
        "GCP": ["gcp", "google cloud", "bigquery"],
        "Snowflake": ["snowflake"],
        "Databricks": ["databricks"],
    },
    "concept": {
        "Machine Learning": ["machine learning", r"\bml\b"],
        "A/B Testing": ["a/b testing", "ab testing", "experimentation"],
        "ETL": [r"\betl\b", "elt\\b"],
        "Data Warehousing": ["data warehous"],
        "Statistics": ["statistic", "regression", "hypothesis testing"],
        "Deep Learning": ["deep learning", "neural network"],
        "LLM/GenAI": ["large language model", r"\bllm\b", "generative ai", "genai", "gpt", "rag\\b"],
        "Spark": ["spark", "pyspark"],
        "PowerPoint/Presentation": ["powerpoint", "stakeholder present"],
    },
}


def extract_skills(text: str) -> list[str]:
    """
    Return canonical skill names found in the given text (job description +
    title). Case-insensitive, word-boundary-ish matching via the patterns above.
    """
    if not text:
        return []
    text_lower = text.lower()
    found = []
    for category_skills in SKILL_TAXONOMY.values():
        for canonical_name, patterns in category_skills.items():
            for pattern in patterns:
                if re.search(pattern, text_lower):
                    found.append(canonical_name)
                    break
    return found


def skill_category(skill_name: str) -> str | None:
    for category, skills in SKILL_TAXONOMY.items():
        if skill_name in skills:
            return category
    return None


# --- Role classification -----------------------------------------------------
# Order matters: checked top to bottom, first match wins. Put more specific
# titles before more generic ones (e.g. "Analytics Engineer" before "Analyst").
ROLE_PATTERNS = [
    ("Analytics Engineer", [r"analytics engineer"]),
    ("BI Developer", [r"\bbi\b.*(developer|engineer)", r"business intelligence (developer|engineer)"]),
    ("Applied AI", [r"applied ai", r"ai engineer", r"machine learning engineer", r"\bml engineer\b"]),
    ("Data Scientist", [r"data scientist"]),
    ("Data Engineer", [r"data engineer"]),
    ("Business Analyst", [r"business analyst"]),
    ("Data Analyst", [r"data analyst"]),
]


def classify_role(title: str) -> str:
    """Bucket a raw job title into one of our tracked role_category values."""
    if not title:
        return "Other"
    title_lower = title.lower()
    for role_name, patterns in ROLE_PATTERNS:
        for pattern in patterns:
            if re.search(pattern, title_lower):
                return role_name
    return "Other"


SENIORITY_PATTERNS = [
    ("senior", [r"\bsenior\b", r"\bsr\.?\b", r"\blead\b", r"\bprincipal\b", r"\bstaff\b"]),
    ("entry", [r"\bjunior\b", r"\bjr\.?\b", r"\bentry.level\b", r"\bintern(ship)?\b", r"\bnew grad\b", r"\bassociate\b"]),
]


def classify_seniority(title: str) -> str:
    if not title:
        return "unknown"
    title_lower = title.lower()
    for level, patterns in SENIORITY_PATTERNS:
        for pattern in patterns:
            if re.search(pattern, title_lower):
                return level
    return "mid"  # default assumption when no explicit signal is present
