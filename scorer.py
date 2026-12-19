"""100% deterministic Python scoring for Ghost-Rate & Reality-Check Radar."""

from __future__ import annotations

from typing import Any

# Transparent Reality Score weights (sum = 1.00)
WEIGHT_SKILL_MATCH = 0.35
WEIGHT_PAY_TRANSPARENCY = 0.25
WEIGHT_RESPONSE_SIGNAL = 0.25
WEIGHT_EXPERIENCE_FIT = 0.15

LOW_SAMPLE_THRESHOLD = 20


def _to_int(value: Any, default: int = 0) -> int:
    if value is None or isinstance(value, bool):
        return int(value) if isinstance(value, bool) else default
    try:
        return int(float(str(value).strip()))
    except (ValueError, TypeError):
        return default


def _to_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip()
    if not text or text.lower() in {"none", "null", "nan"}:
        return None
    try:
        return float(text)
    except (ValueError, TypeError):
        return None


def _parse_skills(raw_skills: Any) -> list[str]:
    """Parse comma-separated or list skills into a clean deduplicated list."""
    if raw_skills is None:
        return []
    if isinstance(raw_skills, list):
        items = [str(s).strip() for s in raw_skills if str(s).strip()]
    else:
        items = [part.strip() for part in str(raw_skills).split(",") if part.strip()]
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        key = item.lower()
        if key not in seen:
            seen.add(key)
            result.append(item)
    return result


def format_salary_band(min_salary_lpa: float | None, max_salary_lpa: float | None, salary_disclosed: int) -> str:
    """Format salary band cleanly in LPA."""
    if salary_disclosed != 1:
        return "Not disclosed"
    if min_salary_lpa is not None and max_salary_lpa is not None:
        return f"{min_salary_lpa:.1f} - {max_salary_lpa:.1f} LPA"
    if min_salary_lpa is not None:
        return f"{min_salary_lpa:.1f}+ LPA"
    if max_salary_lpa is not None:
        return f"Up to {max_salary_lpa:.1f} LPA"
    return "Disclosed (band N/A)"


def score_job(
    job: dict[str, Any],
    selected_skills: list[str] | None = None,
    exp_yrs: float | None = None,
) -> dict[str, Any]:
    """Compute all deterministic reality metrics and weighted score for one job."""
    job_id = job.get("job_id")
    title = str(job.get("title") or "Untitled Role").strip()
    company_name = str(job.get("company_name") or "Unknown Company").strip()
    city = str(job.get("city") or "Unspecified").strip()
    work_mode = str(job.get("work_mode") or "Unspecified").strip() or "Unspecified"
    posted_at = str(job.get("posted_at") or "").strip()

    min_exp = _to_float(job.get("min_experience_yrs"))
    max_exp = _to_float(job.get("max_experience_yrs"))
    min_sal = _to_float(job.get("min_salary_lpa"))
    max_sal = _to_float(job.get("max_salary_lpa"))
    salary_disclosed = 1 if _to_int(job.get("salary_disclosed"), 0) == 1 else 0

    applications_count = _to_int(job.get("applications_count"), 0)
    total_apps = max(0, _to_int(job.get("total_apps"), 0))
    shortlisted_count = max(0, _to_int(job.get("shortlisted_count"), 0))
    viewed_count = max(0, _to_int(job.get("viewed_count"), 0))
    rejected_count = max(0, _to_int(job.get("rejected_count"), 0))
    called_count = max(0, _to_int(job.get("called_count"), 0))

    # 1. Pay Transparency (0 or 100)
    pay_transparency = 100.0 if salary_disclosed == 1 else 0.0

    # 2. Observed Shortlist Rate (%) and Sample Reliability
    shortlist_rate_pct: float | None = None
    response_rate_pct: float | None = None
    response_signal: float | None = None
    if total_apps > 0:
        shortlist_rate_pct = round((shortlisted_count / total_apps) * 100.0, 2)
        active_outcomes = shortlisted_count + viewed_count + called_count + rejected_count
        response_rate_pct = round(min(100.0, (active_outcomes / total_apps) * 100.0), 2)
        shortlist_component = min(100.0, shortlist_rate_pct * 5.0)
        response_signal = round(min(100.0, (0.7 * response_rate_pct) + (0.3 * shortlist_component)), 2)

    sample_status = "Low sample" if total_apps < LOW_SAMPLE_THRESHOLD else "Reliable"

    # 3. Hard Skill Coverage (%) — exact case-insensitive intersection
    job_skills = _parse_skills(job.get("skills"))
    job_skills_lower = {s.lower() for s in job_skills}
    selected_clean = _parse_skills(selected_skills)
    selected_lower = {s.lower() for s in selected_clean}

    matched_skills_lower: set[str] = set()
    skill_match_pct: float | None = None
    if selected_lower:
        matched_skills_lower = selected_lower.intersection(job_skills_lower)
        skill_match_pct = round((len(matched_skills_lower) / len(selected_lower)) * 100.0, 1)

    # 4. Experience Fit (True / False / None)
    experience_fit: bool | None = None
    exp_fit_score: float | None = None
    if exp_yrs is not None:
        exp_val = float(exp_yrs)
        if min_exp is not None and max_exp is not None:
            experience_fit = min_exp <= exp_val <= max_exp
        elif min_exp is not None:
            experience_fit = exp_val >= min_exp
        elif max_exp is not None:
            experience_fit = exp_val <= max_exp
        if experience_fit is not None:
            exp_fit_score = 100.0 if experience_fit else 0.0

    # 5. Overall Reality Score (0-100), re-normalizing weights for missing signals
    weighted_components: list[tuple[float, float]] = [
        (WEIGHT_PAY_TRANSPARENCY, pay_transparency),
    ]
    if skill_match_pct is not None:
        weighted_components.append((WEIGHT_SKILL_MATCH, skill_match_pct))
    if response_signal is not None:
        weighted_components.append((WEIGHT_RESPONSE_SIGNAL, response_signal))
    if exp_fit_score is not None:
        weighted_components.append((WEIGHT_EXPERIENCE_FIT, exp_fit_score))

    total_weight = sum(weight for weight, _ in weighted_components)
    if total_weight > 0:
        raw_score = sum(weight * val for weight, val in weighted_components) / total_weight
        reality_score = round(max(0.0, min(100.0, raw_score)), 1)
    else:
        reality_score = 0.0

    return {
        "job_id": job_id,
        "title": title,
        "company_name": company_name,
        "city": city,
        "work_mode": work_mode,
        "posted_at": posted_at,
        "min_experience_yrs": min_exp,
        "max_experience_yrs": max_exp,
        "min_salary_lpa": min_sal,
        "max_salary_lpa": max_sal,
        "salary_disclosed": salary_disclosed,
        "salary_band_lpa": format_salary_band(min_sal, max_sal, salary_disclosed),
        "applications_count": applications_count,
        "total_apps": total_apps,
        "shortlisted_count": shortlisted_count,
        "viewed_count": viewed_count,
        "rejected_count": rejected_count,
        "called_count": called_count,
        "skills": ", ".join(job_skills),
        "matched_skills": sorted(
            s for s in selected_clean if s.lower() in matched_skills_lower
        ),
        "pay_transparency": pay_transparency,
        "shortlist_rate_pct": shortlist_rate_pct,
        "response_rate_pct": response_rate_pct,
        "response_signal": response_signal,
        "sample_status": sample_status,
        "skill_match_pct": skill_match_pct,
        "experience_fit": experience_fit,
        "reality_score": reality_score,
    }


def score_jobs(
    jobs: list[dict[str, Any]],
    selected_skills: list[str] | None = None,
    exp_yrs: float | None = None,
) -> list[dict[str, Any]]:
    """Score a list of jobs and return them ranked by Reality Score descending."""
    scored = [
        score_job(job, selected_skills=selected_skills, exp_yrs=exp_yrs)
        for job in jobs
        if isinstance(job, dict)
    ]
    scored.sort(
        key=lambda r: (
            r["reality_score"],
            r["shortlist_rate_pct"] if r["shortlist_rate_pct"] is not None else -1.0,
            r["total_apps"],
        ),
        reverse=True,
    )
    return scored


def compute_aggregate_metrics(
    scored_jobs: list[dict[str, Any]],
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute exact aggregate KPIs from scored jobs for dashboard cards and LLM summary."""
    total_roles = len(scored_jobs)
    if total_roles == 0:
        base = {
            "total_roles": 0,
            "avg_pay_transparency_pct": 0.0,
            "avg_shortlist_rate_pct": None,
            "avg_response_rate_pct": None,
            "avg_reality_score": 0.0,
            "avg_skill_match_pct": None,
            "low_sample_roles_count": 0,
            "reliable_roles_count": 0,
            "exp_fit_count": 0,
            "top_role_title": None,
            "top_role_company": None,
            "top_role_score": None,
        }
        if context:
            base.update(context)
        return base

    avg_pay_transparency = round(
        sum(float(j["pay_transparency"]) for j in scored_jobs) / total_roles, 1
    )
    avg_reality_score = round(
        sum(float(j["reality_score"]) for j in scored_jobs) / total_roles, 1
    )

    shortlist_vals = [j["shortlist_rate_pct"] for j in scored_jobs if j["shortlist_rate_pct"] is not None]
    avg_shortlist = round(sum(shortlist_vals) / len(shortlist_vals), 2) if shortlist_vals else None

    response_vals = [j["response_rate_pct"] for j in scored_jobs if j["response_rate_pct"] is not None]
    avg_response = round(sum(response_vals) / len(response_vals), 2) if response_vals else None

    skill_vals = [j["skill_match_pct"] for j in scored_jobs if j["skill_match_pct"] is not None]
    avg_skill_match = round(sum(skill_vals) / len(skill_vals), 1) if skill_vals else None

    low_sample_count = sum(1 for j in scored_jobs if j["sample_status"] == "Low sample")
    reliable_count = total_roles - low_sample_count
    exp_fit_count = sum(1 for j in scored_jobs if j["experience_fit"] is True)
    top_job = scored_jobs[0]

    metrics: dict[str, Any] = {
        "total_roles": total_roles,
        "avg_pay_transparency_pct": avg_pay_transparency,
        "avg_shortlist_rate_pct": avg_shortlist,
        "avg_response_rate_pct": avg_response,
        "avg_reality_score": avg_reality_score,
        "avg_skill_match_pct": avg_skill_match,
        "low_sample_roles_count": low_sample_count,
        "reliable_roles_count": reliable_count,
        "exp_fit_count": exp_fit_count,
        "top_role_title": top_job["title"],
        "top_role_company": top_job["company_name"],
        "top_role_score": top_job["reality_score"],
    }
    if context:
        metrics.update(context)
    return metrics
