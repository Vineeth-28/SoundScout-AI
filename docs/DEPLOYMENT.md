# Deployment

Production runs on a single Linux VPS (Ubuntu, kernel 6.8). Everything is
supervised by systemd and served through Caddy with automatic HTTPS.

## Production topology

```mermaid
flowchart LR
    INET((Internet)) -->|":80 / :443"| CADDY["Caddy 2.6.2<br/>soundscoutai.tech"]
    CADDY -->|reverse_proxy| F["Flask<br/>127.0.0.1:8000"]
    F --> DB[("soundscout.db")]
    SYS[systemd] --> F
    SYS --> RT[soundscout-research.timer]
    SYS --> WT[soundscout-weekly.timer]
    RT --> RS[scheduled_research.py]
    WT --> WK[scheduled_research.py --weekly]
    DOCKER[docker compose] --> SX["SearXNG<br/>127.0.0.1:8888"]
    RS --> SX
```

## Ports

| Port | Service | Exposure |
|---|---|---|
| 80 / 443 | Caddy | Public (TLS on 443, redirect from 80) |
| 8000 | Flask dashboard | **Loopback only** (`DASHBOARD_HOST=127.0.0.1`, pinned in the unit) |
| 8888 | SearXNG | **Loopback only** |

The dashboard must never bind `0.0.0.0` — doing so would expose the admin UI
directly over plain HTTP on the public IP.

## systemd units

Installed under `/etc/systemd/system/` (repo mirrors live in `deploy/`):

| Unit | Type | Purpose |
|---|---|---|
| `soundscout-dashboard.service` | simple | Runs `scripts/dashboard_server.py` from `/opt/soundscout-ai` with `EnvironmentFile=.env`; `Restart=on-failure`, `RestartSec=5` |
| `soundscout-research.service` | oneshot | Runs `scripts/scheduled_research.py`; `TZ=Asia/Kolkata`, `TimeoutStartSec=32400`, `Nice=10` |
| `soundscout-research.timer` | timer | `OnCalendar=Mon,Tue,Wed,Thu,Fri,Sun *-*-* 00:00:00 Asia/Kolkata`, `Persistent=true` |
| `soundscout-saturday.timer` | timer | `OnCalendar=Sat *-*-* 00:00:00 Asia/Kolkata`, `Persistent=true` — the 1-hour Saturday session (scheduled_research.py detects Saturday) |
| `soundscout-report.timer` | timer | `OnCalendar=*-*-* 09:00:00 Asia/Kolkata` — the morning digest; on Sunday the script sends the weekly summary instead |

All four are currently **enabled**; the two services are `static` (started by
their timers only). `Persistent=true` means a job missed while the machine was
down runs once on the next boot — never more than once.

## Reverse proxy & HTTPS

`/etc/caddy/Caddyfile`:

```caddy
soundscoutai.tech, www.soundscoutai.tech {
   reverse_proxy 127.0.0.1:8000
}
```

Caddy obtains and renews the TLS certificate automatically (ACME/Let's Encrypt)
for both hostnames. No certificate paths or manual renewal are configured — that
is intentional and is why certificate automation must be left alone.

**DNS prerequisite:** both hostnames must resolve (A/AAAA) to the VPS public IP
before Caddy can issue a certificate.

## SearXNG

Runs as a Docker Compose service from `searxng/`:

| File | Purpose |
|---|---|
| `searxng/docker-compose.yml` | Container definition; passes `SEARXNG_SECRET_KEY` from the environment |
| `searxng/config/settings.yml` | Instance settings — must enable `json` output |
| `searxng/config/limiter.toml` | Rate limiter config |
| `searxng/.env` | The secret key (**never committed**) |

A committed `searxng/config/settings.yml.example` is provided with the secret
replaced by a placeholder.

## Deploy / restart procedures

```bash
# Dashboard (most common — required after editing templates, since Flask
# caches Jinja templates at startup)
sudo systemctl restart soundscout-dashboard
sudo systemctl status soundscout-dashboard

# Timers
sudo systemctl list-timers --all | grep soundscout
sudo systemctl start soundscout-research.timer     # enable scheduling
sudo systemctl disable --now soundscout-research.timer   # stop scheduling

# After editing a unit file
sudo cp deploy/soundscout-dashboard.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl restart soundscout-dashboard

# Caddy
sudo caddy validate --config /etc/caddy/Caddyfile
sudo systemctl reload caddy
```

**Note:** `app/static/*` is served from disk, so CSS/JS changes need no restart;
`app/templates/*` does (template cache).

## Manual operations

```bash
# One bounded research session by hand
.venv/bin/python scripts/research_session.py --rounds 3 --duration-minutes 15

# Radar scan (SearXNG only, no API cost)
.venv/bin/python scripts/radar_scan.py --kind all --max-results 8 --max-pages 40

# Weekly report + digest without a research session
.venv/bin/python scripts/scheduled_research.py --weekly

# Splice chart snapshot only
.venv/bin/python scripts/fetch_splice_trends.py
```

## Health checks

| Check | Command |
|---|---|
| Dashboard alive | `systemctl is-active soundscout-dashboard` |
| App responding | `curl -u "$DASHBOARD_USER:$DASHBOARD_PASSWORD" http://127.0.0.1:8000/api/status` |
| Public HTTPS | `curl -u ... https://soundscoutai.tech/health` |
| Timers | `systemctl list-timers --all \| grep soundscout` |
| Caddy | `systemctl is-active caddy` |

## Operational cautions

- Do **not** delete `backups/` — they hold the owner's pre-change snapshots.
- Do **not** rotate credentials or API keys as part of routine deploys.
- The budget store `data/budget.json` is live state; deleting it resets the
  weekly spend counter (not a security issue, but it hides real usage).
- `logs/` grows; rotate or prune large run logs manually if needed.