"""Ghost-Rate & Reality-Check Radar — Streamlit Application."""

from __future__ import annotations

from datetime import datetime, timezone
import hmac
import html
import json
import os
from typing import Any

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

from llm_summary import generate_summary_with_status
from mcp_client import HiristMCPClient
from scorer import compute_aggregate_metrics, score_jobs
from snapshot import (
    DEFAULT_SNAPSHOT_PATH,
    generate_fallback_snapshot,
    load_snapshot,
    save_snapshot,
)

load_dotenv()

st.set_page_config(
    page_title="Ghost-Rate & Reality-Check Radar",
    page_icon="📡",
    layout="wide",
)

# Minimal, clean styling for the source badge and 3-line summary box
st.markdown(
    """
    <style>
    .radar-badge {
        display: inline-block;
        padding: 0.25rem 0.7rem;
        border-radius: 999px;
        font-size: 0.82rem;
        font-weight: 600;
        margin-top: 0.35rem;
    }
    .badge-live {
        background-color: #dcfce7;
        color: #166534;
        border: 1px solid #86efac;
    }
    .badge-cache {
        background-color: #dbeafe;
        color: #1e40af;
        border: 1px solid #93c5fd;
    }
    .badge-fallback {
        background-color: #fef3c7;
        color: #92400e;
        border: 1px solid #fcd34d;
    }
    .summary-box {
        padding: 0.9rem 1.1rem;
        border-radius: 0.6rem;
        border-left: 4px solid #2563eb;
        background-color: rgba(37, 99, 235, 0.06);
        line-height: 1.6;
        margin-top: 0.4rem;
        margin-bottom: 0.8rem;
        white-space: pre-line;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


def _derive_cities(jobs: list[dict[str, Any]], preset_cities: list[str] | None = None) -> list[str]:
    cities = set(c.strip() for c in (preset_cities or []) if c and str(c).strip())
    for job in jobs:
        raw_city = str(job.get("city") or "")
        for part in raw_city.split(","):
            name = part.strip()
            if name and name.lower() != "unspecified":
                cities.add(name)
    return sorted(cities)


def _derive_skills(jobs: list[dict[str, Any]], preset_skills: list[str] | None = None) -> list[str]:
    seen: dict[str, str] = {}
    for s in preset_skills or []:
        clean = str(s).strip()
        if clean and clean.lower() not in seen:
            seen[clean.lower()] = clean
    for job in jobs:
        for part in str(job.get("skills") or "").split(","):
            clean = part.strip()
            if clean and clean.lower() not in seen:
                seen[clean.lower()] = clean
    return list(seen.values())


def _derive_work_modes(jobs: list[dict[str, Any]]) -> list[str]:
    modes = {
        str(job.get("work_mode") or "Unspecified").strip() or "Unspecified"
        for job in jobs
    }
    return sorted(modes)


def _apply_payload_to_state(payload: dict[str, Any], source_override: str | None = None) -> None:
    jobs = payload.get("jobs", [])
    st.session_state["raw_jobs"] = jobs
    st.session_state["cities"] = _derive_cities(jobs, payload.get("cities"))
    st.session_state["top_skills"] = _derive_skills(jobs, payload.get("top_skills"))
    st.session_state["data_source"] = source_override or payload.get("source", "Cached Snapshot")
    st.session_state["is_fallback"] = bool(payload.get("is_fallback", False))
    st.session_state["sql_query"] = str(payload.get("sql_query") or "")
    st.session_state["snapshot_time"] = str(payload.get("saved_at") or "")


class _LiveFetchFailed(Exception):
    """Internal sentinel so failed MCP fetches are never cached."""


class _SummaryFallback(Exception):
    """Internal sentinel so fallback summaries are never cached."""

    def __init__(self, text: str, source: str) -> None:
        super().__init__(source)
        self.text = text
        self.source = source


def _get_optional_secret(key: str) -> str:
    val = os.getenv(key, "").strip()
    if val:
        return val
    try:
        secret_val = st.secrets.get(key, "")
        return str(secret_val).strip() if secret_val is not None else ""
    except Exception:
        return ""


@st.cache_data(ttl=60, show_spinner=False)
def _cached_load_snapshot(path: str) -> dict[str, Any] | None:
    return load_snapshot(path)


@st.cache_data(ttl=1800, show_spinner=False)
def _cached_fetch_live_payload(city_arg: str | None) -> dict[str, Any]:
    client = HiristMCPClient()
    jobs = client.fetch_jobs_with_reality_metrics(city=city_arg)
    main_sql = client.last_sql
    if not jobs:
        raise _LiveFetchFailed(client.last_error or "Query returned 0 rows.")
    cities = client.fetch_cities() or _derive_cities(jobs)
    top_skills = client.fetch_top_skills(limit=50) or _derive_skills(jobs)
    return {
        "source": "Live hirist MCP",
        "is_fallback": False,
        "saved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sql_query": main_sql,
        "cities": cities,
        "top_skills": top_skills,
        "jobs": jobs,
    }


@st.cache_data(ttl=1800, show_spinner=False)
def _cached_ai_summary(metrics_json: str) -> tuple[str, str]:
    metrics_dict = json.loads(metrics_json)
    summary_text, summary_src = generate_summary_with_status(metrics_dict)
    if summary_src != "Divyam AI":
        raise _SummaryFallback(summary_text, summary_src)
    return summary_text, summary_src


def _init_state() -> None:
    if "initialized" in st.session_state:
        return
    cached = _cached_load_snapshot(DEFAULT_SNAPSHOT_PATH)
    if cached is not None:
        _apply_payload_to_state(cached, source_override="Cached Snapshot")
        st.session_state["last_notice"] = None
    else:
        fallback = generate_fallback_snapshot()
        _apply_payload_to_state(fallback, source_override="Fallback Demo Data")
        st.session_state["last_notice"] = (
            "warning",
            "No saved snapshot found yet. Displaying fallback demo data — "
            "click **Fetch Live Data & Save Snapshot** to pull real hirist MCP rows.",
        )
    st.session_state["ai_summary"] = None
    st.session_state["ai_summary_source"] = None
    st.session_state["ai_summary_key"] = None
    st.session_state["initialized"] = True


def _filter_jobs(
    jobs: list[dict[str, Any]],
    city: str,
    work_modes: list[str],
    min_salary_lpa: float,
    include_undisclosed_pay: bool,
) -> list[dict[str, Any]]:
    filtered: list[dict[str, Any]] = []
    city_target = city.strip().lower()
    allowed_modes = {m.strip().lower() for m in work_modes}

    for job in jobs:
        if city_target != "all":
            job_cities = {
                part.strip().lower()
                for part in str(job.get("city") or "").split(",")
                if part.strip()
            }
            if city_target not in job_cities:
                continue

        if allowed_modes:
            mode = (str(job.get("work_mode") or "Unspecified").strip() or "Unspecified").lower()
            if mode not in allowed_modes:
                continue

        if min_salary_lpa > 0:
            disclosed = str(job.get("salary_disclosed", 0)).strip() in {"1", "True", "true"}
            if not disclosed:
                if not include_undisclosed_pay:
                    continue
            else:
                try:
                    max_sal = float(job["max_salary_lpa"]) if job.get("max_salary_lpa") is not None else None
                except (ValueError, TypeError):
                    max_sal = None
                if max_sal is None or max_sal < min_salary_lpa:
                    continue

        filtered.append(job)
    return filtered


def _render_source_badge(source: str, is_fallback: bool, saved_at: str) -> None:
    if is_fallback:
        badge_cls = "badge-fallback"
        label = "⚠ Fallback Demo Data (Offline Sample)"
    elif source == "Live hirist MCP":
        badge_cls = "badge-live"
        label = "● Live hirist MCP"
    else:
        badge_cls = "badge-cache"
        label = "● Cached Snapshot"

    time_note = f"  ·  Updated {saved_at}" if saved_at else ""
    st.markdown(
        f'<span class="radar-badge {badge_cls}">{label}</span>'
        f'<span style="color:#6b7280;font-size:0.84rem;margin-left:0.5rem;">{time_note}</span>',
        unsafe_allow_html=True,
    )


def main() -> None:
    _init_state()

    # Sidebar Controls & Filters
    with st.sidebar:
        st.header("Radar Controls")
        admin_passcode = _get_optional_secret("ADMIN_PASSCODE")
        entered_passcode = ""
        if admin_passcode:
            entered_passcode = st.text_input(
                "Admin passcode (for live refresh)",
                type="password",
                placeholder="Required for live MCP fetch",
            )
        fetch_clicked = st.button(
            "Fetch Live Data & Save Snapshot",
            type="primary",
            use_container_width=True,
        )
        load_clicked = st.button(
            "Load Cached Snapshot (Offline Mode)",
            use_container_width=True,
        )

        st.divider()
        st.subheader("Filters")

        city_options = ["All"] + st.session_state.get("cities", [])
        selected_city = st.selectbox("City", options=city_options, index=0)

        skill_options = st.session_state.get("top_skills", [])
        selected_skills = st.multiselect(
            "Skills (exact match)",
            options=skill_options,
            default=[],
            placeholder="Select skills to score match %",
        )

        exp_yrs = st.slider(
            "Years of Experience",
            min_value=0.0,
            max_value=20.0,
            value=3.0,
            step=0.5,
        )

        min_salary_lpa = st.number_input(
            "Expected Min Salary (LPA)",
            min_value=0.0,
            max_value=200.0,
            value=0.0,
            step=2.0,
        )
        include_undisclosed_pay = st.checkbox(
            "Keep undisclosed-salary roles",
            value=True,
            disabled=(min_salary_lpa == 0.0),
        )

        available_modes = _derive_work_modes(st.session_state.get("raw_jobs", []))
        selected_modes = st.multiselect(
            "Notice / Work Mode",
            options=available_modes,
            default=[],
            placeholder="All work modes",
        )

    # Handle Data Action Buttons
    if fetch_clicked:
        if admin_passcode and not hmac.compare_digest(entered_passcode.strip(), admin_passcode):
            st.session_state["last_notice"] = (
                "warning",
                "Invalid admin passcode. Public visitors can still use **Load Cached Snapshot (Offline Mode)**.",
            )
        else:
            with st.spinner("Querying hirist MCP (read-only MySQL 8, shared 30-min cache)..."):
                city_arg = None if selected_city == "All" else selected_city
                try:
                    payload = _cached_fetch_live_payload(city_arg)
                    saved_path = save_snapshot(payload, DEFAULT_SNAPSHOT_PATH)
                    _cached_load_snapshot.clear()
                    _apply_payload_to_state(payload, source_override="Live hirist MCP")
                    st.session_state["last_notice"] = (
                        "success",
                        f"Fetched **{len(payload['jobs'])}** active roles from live hirist MCP "
                        f"and saved snapshot to `{saved_path}`.",
                    )
                    st.rerun()
                except _LiveFetchFailed as exc:
                    st.session_state["last_notice"] = (
                        "error",
                        f"Live fetch failed: {exc} Keeping current dataset.",
                    )

    if load_clicked:
        cached = _cached_load_snapshot(DEFAULT_SNAPSHOT_PATH)
        if cached is not None:
            _apply_payload_to_state(cached, source_override="Cached Snapshot")
            st.session_state["last_notice"] = (
                "info",
                f"Loaded **{len(cached.get('jobs', []))}** roles from `{DEFAULT_SNAPSHOT_PATH}` (offline mode).",
            )
            st.rerun()
        else:
            fallback = generate_fallback_snapshot()
            _apply_payload_to_state(fallback, source_override="Fallback Demo Data")
            st.session_state["last_notice"] = (
                "warning",
                f"No snapshot file found at `{DEFAULT_SNAPSHOT_PATH}`. Loaded fallback demo data instead.",
            )
            st.rerun()

    # Header + Data Source Badge
    st.title("Ghost-Rate & Reality-Check Radar")
    _render_source_badge(
        source=st.session_state.get("data_source", "Cached Snapshot"),
        is_fallback=bool(st.session_state.get("is_fallback", False)),
        saved_at=st.session_state.get("snapshot_time", ""),
    )

    notice = st.session_state.get("last_notice")
    if isinstance(notice, tuple) and len(notice) == 2:
        level, message = notice
        if level == "success":
            st.success(message)
        elif level == "warning":
            st.warning(message)
        elif level == "error":
            st.error(message)
        else:
            st.info(message)

    # Filter & Deterministically Score Jobs
    filtered_raw_jobs = _filter_jobs(
        jobs=st.session_state.get("raw_jobs", []),
        city=selected_city,
        work_modes=selected_modes,
        min_salary_lpa=float(min_salary_lpa),
        include_undisclosed_pay=include_undisclosed_pay,
    )
    scored = score_jobs(
        jobs=filtered_raw_jobs,
        selected_skills=selected_skills,
        exp_yrs=float(exp_yrs),
    )
    metrics = compute_aggregate_metrics(
        scored,
        context={
            "city": selected_city,
            "selected_skills": selected_skills,
            "exp_yrs": float(exp_yrs),
            "min_salary_lpa": float(min_salary_lpa),
            "work_modes": selected_modes or ["All"],
        },
    )

    st.divider()

    # 4 KPI Cards
    kpi1, kpi2, kpi3, kpi4 = st.columns(4)
    kpi1.metric(
        label="Avg Pay Transparency",
        value=f"{metrics['avg_pay_transparency_pct']:.1f}%",
        help="Share of analyzed roles with disclosed salary bands.",
    )
    shortlist_val = (
        f"{metrics['avg_shortlist_rate_pct']:.2f}%"
        if metrics["avg_shortlist_rate_pct"] is not None
        else "N/A"
    )
    kpi2.metric(
        label="Avg Shortlist Rate",
        value=shortlist_val,
        help="Mean (shortlisted_count / total_apps) × 100 across roles with applications.",
    )
    kpi3.metric(
        label="Total Active Roles Analyzed",
        value=f"{metrics['total_roles']}",
        help="Active roles matching your current sidebar filters.",
    )
    kpi4.metric(
        label="Low-Sample Roles Count",
        value=f"{metrics['low_sample_roles_count']}",
        help="Roles with fewer than 20 recorded applications (flagged as Low sample).",
    )

    # Optional Divyam AI Summary Box
    st.markdown("")
    btn_col, note_col = st.columns([1.4, 3.6])
    summary_clicked = btn_col.button(
        "Generate AI Reality Summary (Divyam AI)",
        use_container_width=True,
    )
    note_col.caption(
        "Uses only deterministic computed stats above. Automatically falls back to a local "
        "plain-text 3-line summary if Divyam AI is unconfigured or unavailable."
    )

    if summary_clicked:
        with st.spinner("Generating concise 3-line reality summary..."):
            metrics_json = json.dumps(metrics, sort_keys=True, default=str)
            try:
                summary_text, summary_src = _cached_ai_summary(metrics_json)
            except _SummaryFallback as fb:
                summary_text, summary_src = fb.text, fb.source
            st.session_state["ai_summary"] = summary_text
            st.session_state["ai_summary_source"] = summary_src

    if st.session_state.get("ai_summary"):
        src_label = st.session_state.get("ai_summary_source") or "Summary"
        escaped_summary = html.escape(st.session_state["ai_summary"])
        st.markdown(
            f'<div class="summary-box">{escaped_summary}</div>',
            unsafe_allow_html=True,
        )
        st.caption(f"Summary source: {src_label}")

    # Ranked Roles Table
    st.subheader("Ranked Active Roles")
    st.caption(
        "Reality Score weights: **35%** Skill Match · **25%** Pay Transparency · "
        "**25%** Response/Shortlist Signal · **15%** Experience Fit "
        "(missing signals are re-normalized automatically without penalty)."
    )

    if not scored:
        st.info("No roles match the current filter combination. Relax a filter in the sidebar to view results.")
    else:
        table_rows = []
        for row in scored:
            exp_fit_label = (
                "Fit"
                if row["experience_fit"] is True
                else ("Outside" if row["experience_fit"] is False else "N/A")
            )
            table_rows.append(
                {
                    "Job ID": row["job_id"],
                    "Reality Score": row["reality_score"],
                    "Job Title": row["title"],
                    "Company": row["company_name"],
                    "City": row["city"],
                    "Work Mode": row["work_mode"],
                    "Pay Disclosed": "Yes" if row["salary_disclosed"] == 1 else "No",
                    "Salary Band (LPA)": row["salary_band_lpa"],
                    "Shortlist Rate %": row["shortlist_rate_pct"],
                    "Response Rate %": row["response_rate_pct"],
                    "Sample Status": row["sample_status"],
                    "Skill Match %": row["skill_match_pct"],
                    "Exp Fit": exp_fit_label,
                    "Total Apps": row["total_apps"],
                }
            )

        df = pd.DataFrame(table_rows)
        st.dataframe(
            df,
            use_container_width=True,
            hide_index=True,
            column_config={
                "Job ID": st.column_config.NumberColumn("Job ID", format="%d"),
                "Reality Score": st.column_config.ProgressColumn(
                    "Reality Score",
                    min_value=0.0,
                    max_value=100.0,
                    format="%.1f",
                ),
                "Shortlist Rate %": st.column_config.NumberColumn(
                    "Shortlist Rate %",
                    format="%.2f%%",
                ),
                "Response Rate %": st.column_config.NumberColumn(
                    "Response Rate %",
                    format="%.2f%%",
                ),
                "Skill Match %": st.column_config.NumberColumn(
                    "Skill Match %",
                    format="%.1f%%",
                ),
                "Total Apps": st.column_config.NumberColumn("Total Apps", format="%d"),
            },
        )

    # Expandable SQL & Data Receipt (Audit Trail)
    with st.expander("SQL & Data Receipt"):
        sql_text = st.session_state.get("sql_query") or "-- No SQL query recorded."
        st.markdown("**Exact SQL Query Used**")
        st.code(sql_text, language="sql")

        if scored:
            st.markdown("**Inspect Raw Counts & Score Breakdown by Job**")
            option_labels = {
                f"[{r['job_id']}] {r['title']} — {r['company_name']}": r
                for r in scored
            }
            selected_label = st.selectbox(
                "Select a job to audit",
                options=list(option_labels.keys()),
                index=0,
            )
            selected_job = option_labels[selected_label]

            c1, c2 = st.columns(2)
            with c1:
                st.markdown("**Raw Database Counts**")
                st.json(
                    {
                        "job_id": selected_job["job_id"],
                        "posted_at": selected_job["posted_at"],
                        "jobs.applications_count": selected_job["applications_count"],
                        "applications.total_apps": selected_job["total_apps"],
                        "shortlisted_count": selected_job["shortlisted_count"],
                        "viewed_count": selected_job["viewed_count"],
                        "called_count": selected_job["called_count"],
                        "rejected_count": selected_job["rejected_count"],
                        "salary_disclosed": selected_job["salary_disclosed"],
                        "min_salary_lpa": selected_job["min_salary_lpa"],
                        "max_salary_lpa": selected_job["max_salary_lpa"],
                        "min_experience_yrs": selected_job["min_experience_yrs"],
                        "max_experience_yrs": selected_job["max_experience_yrs"],
                        "skills": selected_job["skills"],
                    }
                )
            with c2:
                st.markdown("**Deterministic Scoring Breakdown**")
                st.json(
                    {
                        "reality_score": selected_job["reality_score"],
                        "pay_transparency": selected_job["pay_transparency"],
                        "shortlist_rate_pct": selected_job["shortlist_rate_pct"],
                        "response_rate_pct": selected_job["response_rate_pct"],
                        "response_signal": selected_job["response_signal"],
                        "sample_status": selected_job["sample_status"],
                        "skill_match_pct": selected_job["skill_match_pct"],
                        "matched_skills": selected_job["matched_skills"],
                        "experience_fit": selected_job["experience_fit"],
                    }
                )
        else:
            st.caption("No filtered jobs available to inspect.")


if __name__ == "__main__":
    main()
