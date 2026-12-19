"""Divyam AI short-summary helper with strict deterministic fallback."""

from __future__ import annotations

import json
import os
from typing import Any

from dotenv import load_dotenv
from openai import OpenAI

DEFAULT_TIMEOUT_SECONDS = 10.0

PLACEHOLDER_VALUES = {
    "",
    "your_divyam_api_key_here",
    "your_divyam_base_url_here",
    "your_divyam_model_here",
}


def _clean_three_lines(text: str) -> str:
    """Normalize output to at most 3 crisp, non-empty plain-text lines."""
    lines = [line.strip().lstrip("-*• ").strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return ""
    return "\n".join(lines[:3])


def _deterministic_fallback_summary(metrics_dict: dict[str, Any]) -> str:
    """Generate a factual 3-line summary purely from computed metrics."""
    total_roles = metrics_dict.get("total_roles", 0)
    if not total_roles:
        return (
            "No active roles matched the current filters.\n"
            "Try clearing City, Work Mode, or Expected Min Salary constraints.\n"
            "Then re-check pay transparency and shortlist rates across a wider slice."
        )

    pay_pct = metrics_dict.get("avg_pay_transparency_pct", 0.0)
    shortlist_pct = metrics_dict.get("avg_shortlist_rate_pct")
    response_pct = metrics_dict.get("avg_response_rate_pct")
    low_sample = metrics_dict.get("low_sample_roles_count", 0)
    reliable = metrics_dict.get("reliable_roles_count", 0)
    avg_score = metrics_dict.get("avg_reality_score", 0.0)
    top_title = metrics_dict.get("top_role_title") or "top role"
    top_company = metrics_dict.get("top_role_company") or "listed company"
    top_score = metrics_dict.get("top_role_score")

    shortlist_txt = f"{shortlist_pct:.2f}%" if shortlist_pct is not None else "N/A"
    response_txt = f"{response_pct:.2f}%" if response_pct is not None else "N/A"
    top_score_txt = f"{top_score:.1f}/100" if top_score is not None else "N/A"

    line1 = (
        f"Across {total_roles} active roles, avg Reality Score is {avg_score:.1f}/100 "
        f"with {pay_pct:.1f}% pay transparency."
    )
    line2 = (
        f"Observed shortlist rate averages {shortlist_txt} (activity rate {response_txt}); "
        f"{reliable} reliable vs {low_sample} low-sample (<20 apps) postings."
    )
    line3 = (
        f"Top ranked lead: {top_title} at {top_company} ({top_score_txt}) — "
        f"verify exact counts in SQL & Data Receipt before applying."
    )
    return "\n".join([line1, line2, line3])


def _is_configured(api_key: str, base_url: str, model: str) -> bool:
    return (
        api_key.lower() not in PLACEHOLDER_VALUES
        and base_url.lower() not in PLACEHOLDER_VALUES
        and model.lower() not in PLACEHOLDER_VALUES
    )


def _get_secret(key: str) -> str:
    """Read a secret from environment variables or Streamlit Cloud `st.secrets`."""
    val = os.getenv(key, "").strip()
    if val:
        return val
    try:
        import streamlit as st

        secret_val = st.secrets.get(key, "")
        return str(secret_val).strip() if secret_val is not None else ""
    except Exception:
        return ""


def generate_summary_with_status(metrics_dict: dict[str, Any]) -> tuple[str, str]:
    """Generate a 3-line summary and return `(summary_text, source_label)`."""
    load_dotenv()
    api_key = _get_secret("DIVYAM_API_KEY")
    base_url = _get_secret("DIVYAM_BASE_URL")
    model = _get_secret("DIVYAM_MODEL")

    if not _is_configured(api_key, base_url, model):
        return (
            _deterministic_fallback_summary(metrics_dict),
            "Deterministic Fallback (Divyam AI env vars not configured)",
        )

    system_prompt = (
        "You are a concise engineering career analyst. "
        "Summarize ONLY the provided deterministic hiring-radar JSON metrics. "
        "Do NOT invent any numbers, companies, or facts. "
        "Respond with EXACTLY 3 crisp plain-text lines (no headers, no bullets, no markdown) "
        "highlighting signal quality, sample reliability, and one concrete takeaway for a software engineer."
    )

    user_prompt = (
        "Deterministic metrics:\n"
        f"{json.dumps(metrics_dict, ensure_ascii=False, default=str)}"
    )

    try:
        client = OpenAI(
            api_key=api_key,
            base_url=base_url,
            timeout=DEFAULT_TIMEOUT_SECONDS,
        )
        completion = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.2,
            max_tokens=200,
            timeout=DEFAULT_TIMEOUT_SECONDS,
        )
        raw_content = (
            completion.choices[0].message.content
            if completion.choices and completion.choices[0].message
            else ""
        )
        cleaned = _clean_three_lines(raw_content or "")
        if not cleaned:
            return (
                _deterministic_fallback_summary(metrics_dict),
                "Deterministic Fallback (empty LLM response)",
            )
        return cleaned, "Divyam AI"
    except Exception:
        return (
            _deterministic_fallback_summary(metrics_dict),
            "Deterministic Fallback (Divyam AI unavailable or timed out)",
        )


def generate_summary(metrics_dict: dict[str, Any]) -> str:
    """Return a crisp 3-line summary derived strictly from deterministic metrics."""
    summary, _ = generate_summary_with_status(metrics_dict)
    return summary
