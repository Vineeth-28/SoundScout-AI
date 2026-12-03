# Tech Stack

Verified against `.venv` and `requirements*.txt` on the deployment host.

## Runtime

| Component | Version | Notes |
|---|---|---|
| Python | 3.12.3 | System interpreter; the app runs from `.venv` |
| Flask | 3.1.3 | Dashboard + JSON API |
| Werkzeug | 3.1.9 | WSGI toolkit (Flask dependency) |
| Jinja2 | 3.1.6 | Template rendering (templates cached at startup) |
| requests | 2.34.2 | HTTP client for SearXNG, OpenRouter, Telegram, page fetches |
| urllib3 | 2.8.0 | Transport under `requests` |
| certifi | 2026.11.20 | CA bundle |
| SQLite | stdlib `sqlite3` | No external driver, no ORM |

Supporting libs pulled in by Flask: `click` 8.5.1, `blinker` 1.9.0,
`itsdangerous` 2.2.0, `MarkupSafe` 3.0.4.

## Development / test

| Component | Version | Notes |
|---|---|---|
| pytest | 9.2.0 | Test runner (`pytest.ini` pins `testpaths = tests`) |
| pluggy | 1.7.0 | pytest plugin core |
| iniconfig | 2.3.1 | pytest config parsing |

Declared in `requirements.txt` (runtime) and `requirements-dev.txt`
(`-r requirements.txt` + pytest). Ranges are intentionally loose
(`requests>=2.31,<3`, `Flask>=3.0,<4`, `pytest>=8.0`).

## Frontend

Deliberately dependency-free — **no framework, no bundler, no npm**.

| Piece | Location | Notes |
|---|---|---|
| Markup | `app/templates/index.html` | Single page, 11 `<section class="view-panel">` views, inline SVG sprite |
| Styles | `app/static/css/style.css` | Dark design system, CSS custom properties, responsive breakpoints |
| Logic | `app/static/js/app.js` | Hash router (`navigate` + `VIEW_LOADERS`), fetch-based data loading, SVG charts |
| Icons | inline `<symbol>` sprite | `i-overview`, `i-search`, `i-packs`, `i-trends`, `i-analyzer`, `i-library`, `i-radar`, `i-fav`, `i-history`, `i-reports`, `i-settings`, `i-spark` |

Rationale: no build step means the VPS only needs Python, and there is nothing to
rebuild or version-manage on deploy.

## External services

| Service | Role | Client |
|---|---|---|
| **SearXNG** | Primary meta-search, self-hosted in Docker | `app/websearch/searxng.py` |
| **DuckDuckGo** | Automatic search fallback | `app/websearch/search.py` |
| **OpenRouter** | LLM classification/scoring | `app/ai/openrouter_client.py` |
| **Telegram Bot API** | Daily/weekly digests | `app/notify.py` |

## Infrastructure

| Component | Role |
|---|---|
| **systemd** | Service + timer supervision (`deploy/*.service`, `deploy/*.timer`) |
| **Caddy** | TLS termination + reverse proxy (80/443 → 127.0.0.1:8000) |
| **Docker Compose** | Runs the SearXNG container (`searxng/docker-compose.yml`) |

## Tooling conventions

- **Tests:** pytest, 22 modules under `tests/`, 267 passing at last verification.
- **Logging:** stdlib `logging` with `RotatingFileHandler` for security and
  notification logs; run logs are plain files under `logs/`.
- **Config:** environment variables loaded from `.env` (see
  [ENVIRONMENT_VARIABLES.md](ENVIRONMENT_VARIABLES.md)), plus two JSON policy
  files: `data/research_topics.json` and `data/radar_sources.json`.

## What is deliberately *not* used

| Not used | Why |
|---|---|
| Django / FastAPI | Flask is enough for a single-owner dashboard |
| SQLAlchemy / Alembic | Direct SQL + additive `ALTER TABLE` migrations keep it simple |
| React / Vue / Vite | Zero build step on the VPS |
| Celery / Redis | No queue needed; subprocesses + `flock` cover single-flight |
| numpy / librosa / ffmpeg | Not installed — this is why the AI Sound Analyzer does no audio DSP |