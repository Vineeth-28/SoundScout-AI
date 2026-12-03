# Environment Variables

Every variable the code reads, what it does, and whether it is required.
**No real values appear here** — placeholders only. The authoritative template is
`.env.example` in the repository root.

## Required for live AI research

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `OPENROUTER_API_KEY` | **Yes** (for any LLM call) | — | Bearer key for OpenRouter. Without it a session exits with code `2` and the run is not started. |

## AI configuration (optional)

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `OPENROUTER_MODEL` | No | `deepseek/deepseek-v4.1-flash` | Model id used for classification/scoring |
| `OPENROUTER_BASE_URL` | No | `https://openrouter.ai/api/v1` | API base URL override |

## Application paths (optional)

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `SOUNDSCOUT_DB` | No | `<project>/soundscout.db` | SQLite file path. **Tests set this to a temp file** |
| `SOUNDSCOUT_TOPICS_FILE` | No | `<project>/data/research_topics.json` | Topic strategy (genres × resource types) |
| `SOUNDSCOUT_BUDGET_FILE` | No | `<project>/data/budget.json` | Weekly budget store |
| `SOUNDSCOUT_REPORTS_DIR` | No | `<project>/reports` | Report output directory |
| `SOUNDSCOUT_NOTIFY_LOG` | No | `<project>/logs/notifications.log` | Notification log path |
| `SOUNDSCOUT_RADAR_SOURCES` | No | `<project>/data/radar_sources.json` | Radar source policy (denylist + queries) |
| `SOUNDSCOUT_RADAR_DISABLE` | No | unset | When set (e.g. `1`), skips the radar refresh entirely. **Pinned to `1` in `conftest.py`** so tests never hit the network |

## Dashboard / serving

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `DASHBOARD_HOST` | No | `127.0.0.1` | Bind address. **Must stay loopback** in production (pinned in the systemd unit) |
| `DASHBOARD_PORT` | No | `8000` | Bind port (pinned in the unit) |
| `DASHBOARD_USER` | **Yes** (for the dashboard) | — | HTTP Basic auth username |
| `DASHBOARD_PASSWORD` | **Yes** (for the dashboard) | — | HTTP Basic auth password. With it unset, protected routes return `503` by design rather than exposing an unauthenticated UI |

## Security / rate limiting

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `DASHBOARD_MAX_LOGIN_ATTEMPTS` | No | `10` | Failed logins per IP within the window before lockout |
| `DASHBOARD_LOGIN_WINDOW_SECONDS` | No | `300` | Sliding window length |
| `DASHBOARD_LOCKOUT_SECONDS` | No | `900` | Lockout duration (HTTP 429 + Retry-After) |
| `DASHBOARD_SECURITY_LOG` | No | `<project>/logs/security.log` | Security event log (never contains passwords/keys) |

## Budget

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `SOUNDSCOUT_WEEKLY_BUDGET_INR` | No | `100` | Hard weekly cap in ₹ |
| `SOUNDSCOUT_USD_INR` | No | `93.08` | Conversion rate used to compare spend to the cap |
| `SOUNDSCOUT_WEEKLY_BUDGET_USD` | No | — | Overrides the INR-derived USD cap if set |

## Search backend

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `SEARXNG_URL` | No | `http://127.0.0.1:8888` | Local SearXNG base URL |

## Sound search (optional)

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `FREESOUND_API_KEY` | No | — | Enables the in-app free/CC sound search on Discovery Search. Free key from freesound.org. Set via `scripts/freesound_setup.py set-key` (hidden prompt, `.env` written mode 0600). Without it the endpoint reports `configured: false` instead of erroring |

## Notifications (Telegram chosen; email exists but unused for reports)

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `TELEGRAM_BOT_TOKEN` | No | — | Bot token (set only via `scripts/telegram_setup.py set-token`) |
| `TELEGRAM_CHAT_ID` | No | — | Destination chat id |
| `SOUNDSCOUT_SMTP_HOST` | No | — | SMTP host (email path) |
| `SOUNDSCOUT_SMTP_PORT` | No | `587` | SMTP port (465 = implicit TLS, else STARTTLS) |
| `SOUNDSCOUT_SMTP_USER` | No | — | SMTP username |
| `SOUNDSCOUT_SMTP_PASSWORD` | No | — | SMTP password |
| `SOUNDSCOUT_EMAIL_FROM` | No | — | From address |
| `SOUNDSCOUT_EMAIL_TO` | No | — | To address |

Note: `_report_notifier()` **strips** the SMTP/email variables before sending, so
reports go to Telegram regardless of whether email is configured.

## Deployment / runtime (set by units, not by humans)

| Variable | Set by | Value |
|---|---|---|
| `TZ` | `deploy/soundscout-research.service`, `...-weekly.service` | `Asia/Kolkata` |
| `DASHBOARD_HOST`, `DASHBOARD_PORT` | `deploy/soundscout-dashboard.service` | `127.0.0.1`, `8000` |
| `SEARXNG_SECRET_KEY` | `searxng/.env` (Docker Compose) | SearXNG's own secret — **not committed** |

## Safe placeholder example

```dotenv
OPENROUTER_API_KEY=sk-or-v1-REPLACE_ME
DASHBOARD_USER=admin
DASHBOARD_PASSWORD=CHANGE_ME_LONG_RANDOM_STRING
TELEGRAM_BOT_TOKEN=123456789:REPLACE_ME
TELEGRAM_CHAT_ID=000000000
SEARXNG_SECRET_KEY=CHANGE_ME_LONG_RANDOM_STRING
```

## Notes

- `.env` is loaded by both the dashboard and the scripts (a small `load_env_file`
  helper), and by systemd via `EnvironmentFile=`.
- `.env` is git-ignored, as is `searxng/.env`. Never commit either.
- The dashboard password and OpenRouter key are owner-managed; rotating them is
  **not** part of any deploy procedure.