# SoundScout AI

A personal **music-production intelligence platform** for bass-music producers.
It continuously discovers, verifies and ranks sample packs, presets, plugins,
Max for Live devices, trending sounds and free sound sources — then serves them
through a self-hosted dark-themed dashboard with Telegram reporting.

Built for: **UK Garage · UK Bass · Dubstep · Riddim · Trap · Baile Funk.**

> Personal project — private repository. See `docs/` for the full documentation set.

---

## What it does

| Feature | Description |
|---|---|
| **Sound discovery** | A two-view dashboard: search your discoveries, or jump to Freesound / Looperman with your query preserved |
| **Quick searches** | Bass · Growls · Reese · Wobble · UKG · Dubstep · Riddim · One Shots · FX · Drum Loops · Analog Synths |
| **Favorites** | Bookmark discoveries; open the original source page with one click (`Get ↗`) |
| **Daily research** | Bounded automated discovery (15 min weekdays, 60 min Saturday) over a local SearXNG instance |
| **AI classification** | OpenRouter turns raw results into structured fields, under a hard ₹100/week cap |
| **Morning digest** | One Telegram report at 09:00 IST summarising the previous run (weekly summary on Sundays) |

## Technology at a glance

- **Backend:** Python 3.12, Flask 3.1 (`app/main.py`)
- **Database:** SQLite (stdlib `sqlite3`), single file `soundscout.db`
- **Frontend:** vanilla HTML/CSS/JS (no build step) — `app/templates/index.html`, `app/static/`
- **Search:** local **SearXNG** (primary) → DuckDuckGo (fallback)
- **AI:** **OpenRouter** (`deepseek/deepseek-v4.1-flash`)
- **Scheduling:** systemd timers (`soundscout-research.timer`, `soundscout-weekly.timer`)
- **Serving:** Caddy reverse proxy → HTTPS → Flask on `127.0.0.1:8000`
- **Notifications:** Telegram Bot API (email code path exists but reports are Telegram-only)

## Repository layout (top level)

```
app/        Flask app, research engine, radar, AI client, DB, reports
scripts/    CLI entry points (session runner, scheduler, radar scan, telegram setup)
deploy/     systemd unit + timer files
docs/       full documentation (this set)
tests/      pytest suite
data/       topic strategy + radar source policy (config)
searxng/    SearXNG container config
reports/    generated report output (runtime, git-ignored)
logs/       runtime logs (git-ignored)
backups/    pre-change backups (git-ignored — may contain secrets)
```

## Quick start

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
cp .env.example .env          # then fill in your own values
.venv/bin/python -m pytest -q # run the test suite
.venv/bin/python scripts/dashboard_server.py   # local dashboard on 127.0.0.1:8000
```

See **[docs/SETUP.md](docs/SETUP.md)** for the full local setup and
**[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)** for the VPS deployment.

## Documentation

| Doc | Contents |
|---|---|
| [PROJECT_OVERVIEW](docs/PROJECT_OVERVIEW.md) | Purpose, feature inventory, implementation status |
| [ARCHITECTURE](docs/ARCHITECTURE.md) | System architecture, data flow, Mermaid diagrams |
| [TECH_STACK](docs/TECH_STACK.md) | Every technology and dependency |
| [API_REFERENCE](docs/API_REFERENCE.md) | All 30 HTTP endpoints |
| [API_INTEGRATIONS](docs/API_INTEGRATIONS.md) | External services and their cost/failure handling |
| [DASHBOARD_FEATURES](docs/DASHBOARD_FEATURES.md) | Every dashboard view |
| [RESEARCH_ENGINE](docs/RESEARCH_ENGINE.md) | Discovery, ranking, dedupe, scheduling, budget |
| [TELEGRAM_BOT](docs/TELEGRAM_BOT.md) | Bot, digests, report workflow |
| [DATABASE](docs/DATABASE.md) | Tables, columns, indexes, lifecycle |
| [DEPLOYMENT](docs/DEPLOYMENT.md) | VPS, Caddy, HTTPS, ports, restarts |
| [ENVIRONMENT_VARIABLES](docs/ENVIRONMENT_VARIABLES.md) | Every env var (placeholders only) |
| [SETUP](docs/SETUP.md) | Local install and troubleshooting |
| [TESTING](docs/TESTING.md) | Running and understanding the test suite |
| [SECURITY](docs/SECURITY.md) | Auth, secrets handling, threat notes |
| [KNOWN_ISSUES](docs/KNOWN_ISSUES.md) | Bugs, gaps, technical debt |
| [PROJECT_TREE](docs/PROJECT_TREE.md) | Annotated file tree |
| [CHANGELOG](docs/CHANGELOG.md) | Recorded project history |
| [DEVELOPMENT_CHECKLIST](docs/DEVELOPMENT_CHECKLIST.md) | Authoritative running development log |

## Safety

Secrets live only in `.env` (never committed). Backups, logs and the runtime
database are git-ignored. The dashboard binds to loopback only and is reachable
solely through the HTTPS reverse proxy. See [docs/SECURITY.md](docs/SECURITY.md).
