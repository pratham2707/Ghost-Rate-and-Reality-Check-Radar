"""Snapshot persistence and offline fallback data for Ghost-Rate & Reality-Check Radar."""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_SNAPSHOT_PATH = "data/snapshot.json"


def save_snapshot(data: dict[str, Any], path: str = DEFAULT_SNAPSHOT_PATH) -> str:
    """Atomically save snapshot JSON to disk, creating parent directories automatically."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=str(target.parent),
            prefix=f".{target.stem}_",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = handle.name
            json.dump(data, handle, indent=2, ensure_ascii=False, default=str)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
        return str(target)
    except Exception:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise


def load_snapshot(path: str = DEFAULT_SNAPSHOT_PATH) -> dict[str, Any] | None:
    """Load a previously saved snapshot JSON dict, or return None if unavailable."""
    target = Path(path)
    if not target.is_file():
        return None
    try:
        with target.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
        if isinstance(payload, dict) and isinstance(payload.get("jobs"), list):
            return payload
        return None
    except (OSError, ValueError, TypeError):
        return None


def generate_fallback_snapshot() -> dict[str, Any]:
    """Return a small, realistic fallback dataset when live MCP and snapshot are unavailable."""
    jobs = [
        {
            "job_id": 900101,
            "title": "Senior Backend Engineer (Python / FastAPI)",
            "company_name": "Kaveri Cloud Labs (Sample)",
            "city": "Bengaluru",
            "min_experience_yrs": 4,
            "max_experience_yrs": 7,
            "min_salary_lpa": 26,
            "max_salary_lpa": 38,
            "salary_disclosed": 1,
            "work_mode": "Hybrid",
            "posted_at": "2026-12-16 10:30:00",
            "applications_count": 64,
            "total_apps": 64,
            "shortlisted_count": 11,
            "viewed_count": 29,
            "rejected_count": 10,
            "called_count": 6,
            "skills": "Python, FastAPI, PostgreSQL, Docker, Redis, AWS",
        },
        {
            "job_id": 900102,
            "title": "Data Engineer - Spark & Snowflake",
            "company_name": "Deccan PayTech (Sample)",
            "city": "Hyderabad",
            "min_experience_yrs": 3,
            "max_experience_yrs": 6,
            "min_salary_lpa": 20,
            "max_salary_lpa": 32,
            "salary_disclosed": 1,
            "work_mode": "Hybrid",
            "posted_at": "2026-12-15 14:10:00",
            "applications_count": 88,
            "total_apps": 88,
            "shortlisted_count": 9,
            "viewed_count": 35,
            "rejected_count": 18,
            "called_count": 4,
            "skills": "Python, SQL, Apache Spark, Snowflake, Airflow, AWS",
        },
        {
            "job_id": 900103,
            "title": "Full Stack Engineer (React / Node.js)",
            "company_name": "Sahyadri SaaS (Sample)",
            "city": "Pune",
            "min_experience_yrs": 2,
            "max_experience_yrs": 5,
            "min_salary_lpa": None,
            "max_salary_lpa": None,
            "salary_disclosed": 0,
            "work_mode": "Onsite",
            "posted_at": "2026-12-12 09:00:00",
            "applications_count": 112,
            "total_apps": 112,
            "shortlisted_count": 3,
            "viewed_count": 14,
            "rejected_count": 6,
            "called_count": 1,
            "skills": "JavaScript, TypeScript, React, Node.js, PostgreSQL, Docker",
        },
        {
            "job_id": 900104,
            "title": "Staff Platform / DevOps Engineer",
            "company_name": "Narmada Infra AI (Sample)",
            "city": "Bengaluru",
            "min_experience_yrs": 6,
            "max_experience_yrs": 10,
            "min_salary_lpa": 40,
            "max_salary_lpa": 58,
            "salary_disclosed": 1,
            "work_mode": "Remote",
            "posted_at": "2026-12-17 08:45:00",
            "applications_count": 42,
            "total_apps": 42,
            "shortlisted_count": 8,
            "viewed_count": 19,
            "rejected_count": 7,
            "called_count": 5,
            "skills": "Kubernetes, Terraform, AWS, Docker, Go, CI/CD",
        },
        {
            "job_id": 900105,
            "title": "ML Engineer - NLP & Search",
            "company_name": "Indus Vector Systems (Sample)",
            "city": "Delhi NCR",
            "min_experience_yrs": 3,
            "max_experience_yrs": 7,
            "min_salary_lpa": 28,
            "max_salary_lpa": 45,
            "salary_disclosed": 1,
            "work_mode": "Remote",
            "posted_at": "2026-12-18 11:20:00",
            "applications_count": 15,
            "total_apps": 15,
            "shortlisted_count": 3,
            "viewed_count": 7,
            "rejected_count": 2,
            "called_count": 1,
            "skills": "Python, PyTorch, NLP, FastAPI, Docker, SQL",
        },
        {
            "job_id": 900106,
            "title": "Java Microservices Lead",
            "company_name": "Western Bank Digital (Sample)",
            "city": "Mumbai",
            "min_experience_yrs": 5,
            "max_experience_yrs": 9,
            "min_salary_lpa": None,
            "max_salary_lpa": None,
            "salary_disclosed": 0,
            "work_mode": "Hybrid",
            "posted_at": "2026-12-10 16:00:00",
            "applications_count": 74,
            "total_apps": 74,
            "shortlisted_count": 2,
            "viewed_count": 9,
            "rejected_count": 11,
            "called_count": 1,
            "skills": "Java, Spring Boot, Kafka, Microservices, MySQL, Kubernetes",
        },
        {
            "job_id": 900107,
            "title": "Backend Engineer (Go / Distributed Systems)",
            "company_name": "Konkan Telemetry (Sample)",
            "city": "Bengaluru",
            "min_experience_yrs": 2,
            "max_experience_yrs": 5,
            "min_salary_lpa": 22,
            "max_salary_lpa": 34,
            "salary_disclosed": 1,
            "work_mode": "Remote",
            "posted_at": "2026-12-18 16:30:00",
            "applications_count": 11,
            "total_apps": 11,
            "shortlisted_count": 2,
            "viewed_count": 5,
            "rejected_count": 1,
            "called_count": 1,
            "skills": "Go, Kafka, Redis, PostgreSQL, Kubernetes, Docker",
        },
        {
            "job_id": 900108,
            "title": "Analytics Engineer (dbt / BigQuery)",
            "company_name": "Malabar Commerce (Sample)",
            "city": "Hyderabad",
            "min_experience_yrs": 2,
            "max_experience_yrs": 4,
            "min_salary_lpa": 14,
            "max_salary_lpa": 22,
            "salary_disclosed": 1,
            "work_mode": "Hybrid",
            "posted_at": "2026-12-14 12:00:00",
            "applications_count": 53,
            "total_apps": 53,
            "shortlisted_count": 7,
            "viewed_count": 22,
            "rejected_count": 12,
            "called_count": 3,
            "skills": "SQL, Python, dbt, Airflow, BigQuery",
        },
        {
            "job_id": 900109,
            "title": "Frontend Architect (React / Next.js)",
            "company_name": "Vindhya FinServe (Sample)",
            "city": "Mumbai",
            "min_experience_yrs": 6,
            "max_experience_yrs": 11,
            "min_salary_lpa": None,
            "max_salary_lpa": None,
            "salary_disclosed": 0,
            "work_mode": "Onsite",
            "posted_at": "2026-12-09 13:15:00",
            "applications_count": 96,
            "total_apps": 96,
            "shortlisted_count": 1,
            "viewed_count": 8,
            "rejected_count": 4,
            "called_count": 0,
            "skills": "TypeScript, React, Next.js, GraphQL, CSS",
        },
        {
            "job_id": 900110,
            "title": "Founding Backend Engineer (Python / SQL)",
            "company_name": "Aravali Stealth AI (Sample)",
            "city": "Bengaluru",
            "min_experience_yrs": 1,
            "max_experience_yrs": 4,
            "min_salary_lpa": 18,
            "max_salary_lpa": 28,
            "salary_disclosed": 1,
            "work_mode": "Onsite",
            "posted_at": "2026-12-19 07:00:00",
            "applications_count": 0,
            "total_apps": 0,
            "shortlisted_count": 0,
            "viewed_count": 0,
            "rejected_count": 0,
            "called_count": 0,
            "skills": "Python, SQL, FastAPI, Redis, Docker",
        },
    ]

    cities = sorted({j["city"] for j in jobs})
    skill_set: set[str] = set()
    for job in jobs:
        for s in job["skills"].split(","):
            if s.strip():
                skill_set.add(s.strip())

    return {
        "source": "Fallback Demo Data",
        "is_fallback": True,
        "saved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sql_query": "-- Fallback offline demo dataset (no live hirist MCP or saved snapshot available)",
        "cities": cities,
        "top_skills": sorted(skill_set),
        "jobs": jobs,
    }
