"""Read-only HTTP client for the hirist MCP server (MySQL 8)."""

from __future__ import annotations

import json
import os
import re
from typing import Any

import requests
from dotenv import load_dotenv

DEFAULT_MCP_ENDPOINT = "https://www.hirist.com/hiristTechground/mcp"
DEFAULT_TIMEOUT_SECONDS = 10
MAX_ROWS = 500


def _escape_sql_string(value: str) -> str:
    """Escape a string literal safely for MySQL 8 single-quoted literals."""
    cleaned = str(value).replace("\x00", "")
    cleaned = cleaned.replace("\\", "\\\\").replace("'", "''")
    return f"'{cleaned}'"


def _strip_code_fences(text: str) -> str:
    """Remove surrounding markdown code fences if present."""
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", stripped)
        stripped = re.sub(r"\s*```$", "", stripped)
    return stripped.strip()


def _is_single_read_only_select(query: str) -> bool:
    """Check that a SQL query is a single SELECT or WITH ... SELECT statement."""
    cleaned = query.strip().rstrip(";").strip()
    if not cleaned:
        return False
    if ";" in cleaned:
        return False
    return bool(re.match(r"^(SELECT|WITH)\b", cleaned, flags=re.IGNORECASE))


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


class HiristMCPClient:
    """Defensive client for calling the hirist MCP `run_sql` tool over HTTP."""

    def __init__(
        self,
        api_key: str | None = None,
        endpoint: str | None = None,
        timeout: int = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        load_dotenv()
        env_key = _get_secret("HIRIST_MCP_KEY")
        env_endpoint = _get_secret("HIRIST_MCP_URL")
        self.api_key = (api_key if api_key is not None else env_key).strip()
        self.endpoint = (endpoint if endpoint is not None else (env_endpoint or DEFAULT_MCP_ENDPOINT)).strip()
        self.timeout = timeout
        self.last_sql: str = ""
        self.last_error: str | None = None
        self._session_id: str | None = None
        self._initialized: bool = False
        self._request_id: int = 0
        self._session = requests.Session()

    def _sanitize_error(self, message: str) -> str:
        """Ensure bearer keys never appear in error strings."""
        safe = str(message)
        if self.api_key:
            safe = safe.replace(self.api_key, "[REDACTED]")
        return safe

    def _headers(self) -> dict[str, str]:
        auth_value = (
            self.api_key
            if self.api_key.lower().startswith("bearer ")
            else f"Bearer {self.api_key}"
        )
        headers = {
            "Authorization": auth_value,
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "User-Agent": "GhostRateRadar-MCPClient/1.0",
        }
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        return headers

    def _next_id(self) -> int:
        self._request_id += 1
        return self._request_id

    def _parse_http_body(self, response: requests.Response) -> list[dict[str, Any]]:
        """Parse either JSON or SSE (`text/event-stream`) MCP HTTP responses."""
        content_type = response.headers.get("Content-Type", "").lower()
        body = (response.text or "").strip()
        if not body:
            return []

        if "text/event-stream" in content_type or body.startswith("event:") or body.startswith("data:"):
            payloads: list[dict[str, Any]] = []
            data_lines: list[str] = []
            for raw_line in body.splitlines():
                line = raw_line.strip()
                if line.startswith("data:"):
                    data_part = line[5:].strip()
                    if data_part and data_part != "[DONE]":
                        data_lines.append(data_part)
                elif line == "" and data_lines:
                    joined = "\n".join(data_lines)
                    data_lines = []
                    parsed = self._try_parse_json(joined)
                    if isinstance(parsed, dict):
                        payloads.append(parsed)
            if data_lines:
                joined = "\n".join(data_lines)
                parsed = self._try_parse_json(joined)
                if isinstance(parsed, dict):
                    payloads.append(parsed)
            return payloads

        parsed = self._try_parse_json(body)
        if isinstance(parsed, dict):
            return [parsed]
        if isinstance(parsed, list):
            return [item for item in parsed if isinstance(item, dict)]
        return []

    @staticmethod
    def _try_parse_json(text: str) -> Any:
        try:
            return json.loads(text)
        except (TypeError, ValueError):
            return None

    def _post_rpc(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        is_notification: bool = False,
    ) -> dict[str, Any] | None:
        payload: dict[str, Any] = {
            "jsonrpc": "2.0",
            "method": method,
        }
        if not is_notification:
            payload["id"] = self._next_id()
        if params is not None:
            payload["params"] = params

        response = self._session.post(
            self.endpoint,
            headers=self._headers(),
            json=payload,
            timeout=self.timeout,
        )

        session_id = response.headers.get("Mcp-Session-Id") or response.headers.get("mcp-session-id")
        if session_id:
            self._session_id = session_id

        response.raise_for_status()
        if is_notification or response.status_code == 202:
            return None

        messages = self._parse_http_body(response)
        if not messages:
            return None

        target_id = payload.get("id")
        for msg in messages:
            if msg.get("id") == target_id:
                return msg
        return messages[-1]

    def _ensure_initialized(self) -> None:
        """Perform optional MCP initialize handshake for stateful HTTP servers."""
        if self._initialized:
            return
        self._initialized = True
        try:
            self._post_rpc(
                "initialize",
                params={
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {
                        "name": "ghost-rate-radar",
                        "version": "1.0.0",
                    },
                },
            )
            self._post_rpc("notifications/initialized", is_notification=True)
        except requests.RequestException:
            # Some stateless MCP endpoints accept direct tools/call without initialize.
            return
        except Exception:
            return

    def _extract_rows(self, data: Any) -> list[dict[str, Any]]:
        """Normalize diverse MCP/SQL result payloads into `list[dict]`."""
        if data is None:
            return []

        if isinstance(data, list):
            return [row for row in data if isinstance(row, dict)]

        if isinstance(data, str):
            parsed = self._try_parse_json(_strip_code_fences(data))
            if parsed is not None:
                return self._extract_rows(parsed)
            return []

        if not isinstance(data, dict):
            return []

        # Direct structured rows: {"columns": [...], "rows": [[...], ...]}
        if "rows" in data and isinstance(data["rows"], list):
            rows = data["rows"]
            if not rows:
                return []
            if isinstance(rows[0], dict):
                return [r for r in rows if isinstance(r, dict)]
            columns = data.get("columns") or data.get("fields") or data.get("headers")
            if isinstance(columns, list) and columns:
                col_names = [
                    col["name"] if isinstance(col, dict) and "name" in col else str(col)
                    for col in columns
                ]
                return [
                    dict(zip(col_names, row))
                    for row in rows
                    if isinstance(row, (list, tuple))
                ]

        # Common wrapper keys
        for key in ("data", "results", "records", "items"):
            if key in data and isinstance(data[key], (list, dict)):
                extracted = self._extract_rows(data[key])
                if extracted or data[key] == []:
                    return extracted

        # MCP structuredContent field
        if "structuredContent" in data:
            extracted = self._extract_rows(data["structuredContent"])
            if extracted:
                return extracted

        # MCP content block array: [{"type": "text", "text": "..."}]
        if "content" in data and isinstance(data["content"], list):
            collected: list[dict[str, Any]] = []
            text_chunks: list[str] = []
            for block in data["content"]:
                if not isinstance(block, dict):
                    continue
                btype = block.get("type")
                if btype == "json" and "json" in block:
                    collected.extend(self._extract_rows(block["json"]))
                elif btype == "text" and isinstance(block.get("text"), str):
                    text_chunks.append(block["text"])
            if collected:
                return collected
            if text_chunks:
                combined = "\n".join(text_chunks)
                parsed = self._try_parse_json(_strip_code_fences(combined))
                if parsed is not None:
                    return self._extract_rows(parsed)
                for chunk in text_chunks:
                    extracted = self._extract_rows(chunk)
                    if extracted:
                        return extracted
            return []

        return []

    def is_configured(self) -> bool:
        """Return True when a non-placeholder API key is present."""
        return bool(self.api_key) and self.api_key not in {"YOUR_HIRIST_KEY", "your_hirist_mcp_key_here"}

    def run_sql(self, query: str) -> list[dict]:
        """Execute a single read-only SELECT query via the MCP `run_sql` tool."""
        self.last_error = None
        cleaned_query = query.strip().rstrip(";").strip()
        self.last_sql = cleaned_query

        if not self.is_configured():
            self.last_error = "HIRIST_MCP_KEY is missing or still set to a placeholder in .env."
            return []

        if not _is_single_read_only_select(cleaned_query):
            self.last_error = "Blocked non-SELECT or multi-statement SQL query."
            return []

        try:
            self._ensure_initialized()
            rpc_response = self._post_rpc(
                "tools/call",
                params={
                    "name": "run_sql",
                    "arguments": {"sql": cleaned_query},
                },
            )
            if rpc_response is None:
                self.last_error = "Empty response received from hirist MCP server."
                return []

            if "error" in rpc_response and rpc_response["error"]:
                err_obj = rpc_response["error"]
                err_msg = err_obj.get("message", str(err_obj)) if isinstance(err_obj, dict) else str(err_obj)
                self.last_error = self._sanitize_error(f"MCP error: {err_msg}")
                return []

            result = rpc_response.get("result", rpc_response)
            if isinstance(result, dict) and result.get("isError"):
                err_texts = []
                for block in result.get("content", []) or []:
                    if isinstance(block, dict) and block.get("text"):
                        err_texts.append(str(block["text"]))
                detail = " ".join(err_texts) or "Unknown SQL execution error."
                self.last_error = self._sanitize_error(f"MCP tool error: {detail}")
                return []

            return self._extract_rows(result)
        except requests.Timeout:
            self.last_error = f"Request to hirist MCP timed out after {self.timeout}s."
            return []
        except requests.HTTPError as exc:
            status = exc.response.status_code if exc.response is not None else "unknown"
            detail = ""
            if exc.response is not None:
                raw_text = (exc.response.text or "").strip()
                if raw_text:
                    # Strip HTML tags and collapse whitespace so the error message stays concise
                    plain = re.sub(r"<[^>]+>", " ", raw_text)
                    plain = re.sub(r"\s+", " ", plain).strip()
                    detail = plain[:220]
                server_hdr = exc.response.headers.get("Server", "").strip()
                if server_hdr and not detail:
                    detail = f"Server: {server_hdr}"
                elif server_hdr and server_hdr.lower() not in detail.lower():
                    detail = f"{detail} (Server: {server_hdr})"
            suffix = f" — {detail}" if detail else "."
            self.last_error = self._sanitize_error(f"hirist MCP HTTP error ({status}){suffix}")
            return []
        except requests.RequestException as exc:
            err_text = str(exc)
            if "getaddrinfo failed" in err_text or "NameResolutionError" in err_text:
                self.last_error = self._sanitize_error(
                    f"DNS failed for {self.endpoint} (getaddrinfo failed). "
                    "Check internet/VPN/DNS settings (or HIRIST_MCP_URL in .env), "
                    "or click 'Load Cached Snapshot (Offline Mode)'."
                )
            else:
                self.last_error = self._sanitize_error(f"Network error contacting hirist MCP: {exc}")
            return []
        except Exception as exc:
            self.last_error = self._sanitize_error(f"Unexpected MCP parsing error: {exc}")
            return []

    def fetch_cities(self) -> list[str]:
        """Fetch distinct active job cities from MySQL."""
        query = """
SELECT DISTINCT c.name AS city
FROM cities c
INNER JOIN job_locations jl ON jl.city_id = c.id
INNER JOIN jobs j ON j.id = jl.job_id
WHERE j.status = 'active'
  AND c.name IS NOT NULL
  AND TRIM(c.name) <> ''
ORDER BY c.name ASC
LIMIT 200
""".strip()
        rows = self.run_sql(query)
        cities = [
            str(r.get("city") or r.get("name") or "").strip()
            for r in rows
            if isinstance(r, dict)
        ]
        return sorted({c for c in cities if c})

    def fetch_top_skills(self, limit: int = 50) -> list[str]:
        """Fetch the most frequently listed skills across active jobs."""
        safe_limit = max(1, min(int(limit), MAX_ROWS))
        query = f"""
SELECT js.skill AS skill, COUNT(DISTINCT js.job_id) AS job_count
FROM job_skills js
INNER JOIN jobs j ON j.id = js.job_id
WHERE j.status = 'active'
  AND js.skill IS NOT NULL
  AND TRIM(js.skill) <> ''
GROUP BY js.skill
ORDER BY job_count DESC, js.skill ASC
LIMIT {safe_limit}
""".strip()
        rows = self.run_sql(query)
        skills: list[str] = []
        seen: set[str] = set()
        for r in rows:
            if not isinstance(r, dict):
                continue
            skill = str(r.get("skill") or "").strip()
            key = skill.lower()
            if skill and key not in seen:
                seen.add(key)
                skills.append(skill)
        return skills

    def build_jobs_query(
        self,
        city: str | None = None,
        skills: list[str] | None = None,
        exp_yrs: float | None = None,
        min_salary_lpa: float | None = None,
        min_apps: int = 15,
        limit: int = MAX_ROWS,
    ) -> str:
        """Build the fan-out-safe MySQL 8 query for active jobs + exact outcomes."""
        safe_limit = max(1, min(int(limit), MAX_ROWS))
        where_clauses = ["j.status = 'active'"]
        if min_apps > 0:
            where_clauses.append(f"j.applications_count >= {int(min_apps)}")

        if city and city.strip() and city.strip().lower() != "all":
            escaped_city = _escape_sql_string(city.strip())
            where_clauses.append(
                f"""EXISTS (
        SELECT 1
        FROM job_locations jl_f
        INNER JOIN cities c_f ON c_f.id = jl_f.city_id
        WHERE jl_f.job_id = j.id
          AND c_f.name = {escaped_city}
    )"""
            )

        clean_skills = [s.strip() for s in (skills or []) if isinstance(s, str) and s.strip()]
        if clean_skills:
            escaped_skills = ", ".join(_escape_sql_string(s) for s in clean_skills)
            where_clauses.append(
                f"""EXISTS (
        SELECT 1
        FROM job_skills js_f
        WHERE js_f.job_id = j.id
          AND js_f.skill IN ({escaped_skills})
    )"""
            )

        if exp_yrs is not None:
            exp_val = float(exp_yrs)
            where_clauses.append(
                f"(j.min_experience_yrs IS NULL OR j.min_experience_yrs <= {exp_val:.2f})"
            )
            where_clauses.append(
                f"(j.max_experience_yrs IS NULL OR j.max_experience_yrs >= {exp_val:.2f})"
            )

        if min_salary_lpa is not None and float(min_salary_lpa) > 0:
            sal_val = float(min_salary_lpa)
            where_clauses.append(
                f"(j.salary_disclosed = 1 AND j.max_salary_lpa >= {sal_val:.2f})"
            )

        where_sql = "\n      AND ".join(where_clauses)

        return f"""
WITH filtered_jobs AS (
    SELECT
        j.id,
        j.company_id,
        j.title,
        j.min_experience_yrs,
        j.max_experience_yrs,
        j.min_salary_lpa,
        j.max_salary_lpa,
        j.salary_disclosed,
        j.work_mode,
        j.posted_at,
        j.applications_count
    FROM jobs j
    WHERE {where_sql}
    ORDER BY j.posted_at DESC
    LIMIT {safe_limit}
),
app_stats AS (
    SELECT
        a.job_id,
        COUNT(*) AS total_apps,
        SUM(CASE WHEN a.status = 'Shortlisted' THEN 1 ELSE 0 END) AS shortlisted_count,
        SUM(CASE WHEN a.status = 'Viewed' THEN 1 ELSE 0 END) AS viewed_count,
        SUM(CASE WHEN a.status = 'Rejected' THEN 1 ELSE 0 END) AS rejected_count,
        SUM(CASE WHEN a.status = 'Called' THEN 1 ELSE 0 END) AS called_count
    FROM applications a
    INNER JOIN filtered_jobs fj ON fj.id = a.job_id
    GROUP BY a.job_id
),
skill_stats AS (
    SELECT
        js.job_id,
        GROUP_CONCAT(DISTINCT js.skill ORDER BY js.is_mandatory DESC, js.skill ASC SEPARATOR ', ') AS skills
    FROM job_skills js
    INNER JOIN filtered_jobs fj ON fj.id = js.job_id
    GROUP BY js.job_id
),
city_stats AS (
    SELECT
        jl.job_id,
        GROUP_CONCAT(DISTINCT c.name ORDER BY c.name ASC SEPARATOR ', ') AS city
    FROM job_locations jl
    INNER JOIN cities c ON c.id = jl.city_id
    INNER JOIN filtered_jobs fj ON fj.id = jl.job_id
    GROUP BY jl.job_id
)
SELECT
    fj.id AS job_id,
    fj.title,
    COALESCE(comp.name, 'Unknown Company') AS company_name,
    COALESCE(cs.city, 'Unspecified') AS city,
    fj.min_experience_yrs,
    fj.max_experience_yrs,
    fj.min_salary_lpa,
    fj.max_salary_lpa,
    fj.salary_disclosed,
    fj.work_mode,
    fj.posted_at,
    fj.applications_count,
    COALESCE(ast.total_apps, 0) AS total_apps,
    COALESCE(ast.shortlisted_count, 0) AS shortlisted_count,
    COALESCE(ast.viewed_count, 0) AS viewed_count,
    COALESCE(ast.rejected_count, 0) AS rejected_count,
    COALESCE(ast.called_count, 0) AS called_count,
    COALESCE(ss.skills, '') AS skills
FROM filtered_jobs fj
LEFT JOIN companies comp ON comp.id = fj.company_id
LEFT JOIN app_stats ast ON ast.job_id = fj.id
LEFT JOIN skill_stats ss ON ss.job_id = fj.id
LEFT JOIN city_stats cs ON cs.job_id = fj.id
ORDER BY fj.posted_at DESC
LIMIT {safe_limit}
""".strip()

    def fetch_jobs_with_reality_metrics(
        self,
        city: str | None = None,
        skills: list[str] | None = None,
        exp_yrs: float | None = None,
        min_salary_lpa: float | None = None,
    ) -> list[dict]:
        """Fetch active jobs with exact aggregated application outcomes and skills."""
        query = self.build_jobs_query(
            city=city,
            skills=skills,
            exp_yrs=exp_yrs,
            min_salary_lpa=min_salary_lpa,
        )
        return self.run_sql(query)
