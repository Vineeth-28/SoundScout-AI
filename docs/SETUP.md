# Setup

## Requirements

| Requirement | Notes |
|---|---|
| Python 3.11+ | Developed and deployed on **3.12.3** |
| pip + venv | stdlib `venv` is used |
| A SearXNG instance | Optional for the dashboard; required for research/radar discovery. JSON output must be enabled |
| An OpenRouter API key | Required for live AI research only |
| Docker (optional) | Only to run the bundled SearXNG Compose service |

No Node.js, no compiler toolchain, no database server.

## Local installation

```bash
cd /opt/soundscout-ai

# 1. Virtual environment
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt   # includes runtime deps + pytest

# 2. Configuration
cp .env.example .env
#   then edit .env and set at minimum:
#     DASHBOARD_USER, DASHBOARD_PASSWORD     (dashboard login)
#     OPENROUTER_API_KEY                     (only for live research)

# 3. Database
#   Created automatically on first run (SoundScoutDB._create_tables).
#   Nothing to initialise manually.

# 4. Optional: SearXNG
cd searxng
cp config/settings.yml.example config/settings.yml   # then set a real secret_key
printf 'SEARXNG_SECRET_KEY=%s\n' "$(openssl rand -hex 32)" > .env
docker compose up -d
cd ..
```

## Running locally

```bash
# Dashboard (http://127.0.0.1:8000, HTTP Basic auth)
.venv/bin/python scripts/dashboard_server.py

# Test suite
.venv/bin/python -m pytest -q

# One bounded research session
.venv/bin/python scripts/research_session.py --rounds 3 --duration-minutes 15

# Radar scan (no API cost)
.venv/bin/python scripts/radar_scan.py --kind all

# A weekly report + Telegram digest, without research
.venv/bin/python scripts/scheduled_research.py --weekly
```

## Configuration files

| File | Purpose | Committed? |
|---|---|---|
| `.env` | Secrets and overrides | **No** (git-ignored) |
| `.env.example` | Template with placeholders | Yes |
| `data/research_topics.json` | Research topic strategy | Yes |
| `data/radar_sources.json` | Radar source policy (denylist + queries) | Yes |
| `searxng/config/settings.yml` | SearXNG instance config (contains a secret) | **No** |
| `searxng/config/settings.yml.example` | Same, secret replaced | Yes |
| `pytest.ini` | Test paths and ignore dirs | Yes |

## Verifying the install

```bash
.venv/bin/python -c "import flask, requests; print(flask.__version__, requests.__version__)"
.venv/bin/python -m pytest -q            # expect: 267 passed
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8000/health
```

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Protected routes return `503` | `DASHBOARD_PASSWORD` is unset | Set it in `.env` — this is intentional, not a bug |
| `401` after many attempts | Login rate limiter locked the IP | Wait out `DASHBOARD_LOCKOUT_SECONDS` (default 900s) |
| Research exits with code `2` | `OPENROUTER_API_KEY` missing | Add the key to `.env` |
| Research exits with code `3` | Another run holds the lock | Wait for it, or remove a stale `logs/overnight.lock` |
| Research stops early with a budget message | Weekly ₹100 cap reached | Expected — it resumes next ISO week |
| Search returns nothing | SearXNG down or JSON format disabled | `docker compose ps` in `searxng/`; ensure `formats: [html, json]` |
| Template edits don't appear | Flask caches Jinja templates | `sudo systemctl restart soundscout-dashboard` |
| CSS/JS edits don't appear | Browser cache | Hard-refresh |
| Radar shows nothing | No scan run yet | Press **Scan now**, or run `scripts/radar_scan.py` |
| `pytest` collects files from `backups/` | Stray test copies | `pytest.ini` already sets `norecursedirs`; run `.venv/bin/python -m pytest -q` from the project root |
| A radar scan dies with `Address already in use` | Port in `TIME_WAIT` | Not applicable to the app; this affects only the throwaway preview helper |

## Data safety notes

- Never commit `.env` or `searxng/.env`.
- `backups/` may contain plaintext `.env` copies from earlier hardening — keep it
  git-ignored and consider deleting those backups after any credential rotation.
- `soundscout.db` is runtime state, not source; it is git-ignored by design.