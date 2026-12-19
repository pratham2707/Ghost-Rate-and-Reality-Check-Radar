# Ghost-Rate & Reality-Check Radar

A deterministic, auditable Streamlit dashboard built on the read-only **hirist MCP** (`run_sql`, MySQL 8) with optional 3-line summaries from **Divyam AI**.

## Local Setup

```powershell
copy .env.example .env
# Fill in HIRIST_MCP_KEY, DIVYAM_API_KEY, DIVYAM_BASE_URL, DIVYAM_MODEL
pip install -r requirements.txt
streamlit run app.py
```

## Deploy to Streamlit Community Cloud (Free)

1. Push this repository to **GitHub** (keep `.env`, `.agents/mcp_config.json`, and `.streamlit/secrets.toml` untracked — they are already in `.gitignore`).
2. Go to [share.streamlit.io](https://share.streamlit.io/) and click **New app**.
3. Select your GitHub repo, branch (`main`), and main file path: `app.py`.
4. Open **Advanced settings → Secrets** and paste (replace placeholders with real values):

```toml
HIRIST_MCP_KEY = "your_hirist_mcp_key_here"
DIVYAM_API_KEY = "your_divyam_api_key_here"
DIVYAM_BASE_URL = "your_divyam_base_url_here"
DIVYAM_MODEL = "your_divyam_model_here"

# Optional: protect live MCP refresh on a public URL
# ADMIN_PASSCODE = "choose_a_passcode"
```

5. Click **Deploy**.

### Production Safeguards Built In
- **`st.secrets` + `.env` support:** Works seamlessly both locally and on Streamlit Community Cloud.
- **Shared 30-min caching:** `@st.cache_data(ttl=1800)` caches live MCP fetches and Divyam AI summaries across concurrent users; failed calls and fallbacks are never cached.
- **Atomic snapshot writes:** `snapshot.save_snapshot()` writes to a temp file and swaps via `os.replace()` to prevent corrupted reads under concurrency.
- **Optional admin passcode:** Setting `ADMIN_PASSCODE` in Secrets locks **"Fetch Live Data & Save Snapshot"** so public visitors browse the cached snapshot without burning API quota.
- **Pre-loading real data on Cloud:** `data/snapshot.json` is gitignored by default. Either click **"Fetch Live Data & Save Snapshot"** after deploying, or (if allowed by your event rules) run `git add -f data/snapshot.json` before pushing so the public URL opens pre-loaded with your snapshot.
