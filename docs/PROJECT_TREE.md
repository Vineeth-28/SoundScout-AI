# Project Tree

Annotated layout of `/opt/soundscout-ai`. Paths marked *(runtime)* are
git-ignored.

```
soundscout-ai/
├── app/                          # Application package
│   ├── main.py                   # Flask app: 29 routes, auth, JSON API
│   ├── database.py               # SoundScoutDB — all SQL + additive migrations
│   ├── security.py               # Login rate limiter + security event log
│   ├── notify.py                 # Notifier: Telegram + SMTP, secret redaction
│   ├── reports.py                # ReportGenerator → daily/weekly MD + HTML
│   ├── search.py                 # Deterministic NL interpretation + ranking
│   ├── sound_sources.py          # Freesound / Looperman URL builders (no API key)
│   ├── freesound.py              # REMOVED (API-key client deleted in the final simplification)
│   ├── research_runner.py        # Legacy workflow runner + flock helper
│   ├── ai/
│   │   ├── openrouter_client.py  # OpenRouter client, token accounting, budget guard
│   │   └── research_pipeline.py  # Category-aware classify/score pipeline
│   ├── research/                 # Research engine
│   │   ├── topics.py             # Genre × resource-type strategy
│   │   ├── session.py            # ResearchSession (bounded multi-round loop)
│   │   ├── verification.py       # URL validity/normalise/domain/reachability
│   │   ├── scoring.py            # Relevance + freshness + rank score
│   │   ├── dedupe.py             # URL/title/domain de-duplication
│   │   ├── intelligence.py       # Fixed vocabularies + evidence-based quality
│   │   ├── budget.py             # WeeklyBudget (hard ₹100/week guard)
│   │   └── errors.py             # Typed errors
│   ├── radar/                    # Plugin + Max for Live radar (Phase 7/8)
│   │   ├── sources.py            # Source policy: denylist, priority, queries
│   │   ├── parse.py              # Deterministic field extraction (no LLM)
│   │   └── discover.py           # search → deny-gate → parse → persist
│   ├── trends/
│   │   └── splice.py             # Splice chart fetch/parse + spotlight
│   ├── websearch/
│   │   ├── searxng.py            # SearXNG client (primary)
│   │   ├── search.py             # DuckDuckGo + fallback chain
│   │   └── extract.py            # HTML → readable text
│   ├── scrapers/
│   │   └── base.py               # Stub only — no concrete scrapers
│   ├── templates/
│   │   └── index.html            # Single-page dashboard (11 views)
│   └── static/
│       ├── css/style.css         # Dark design system
│       └── js/app.js             # Router, loaders, renderers, charts
│
├── scripts/                      # CLI entry points
│   ├── dashboard_server.py       # WSGI server for the dashboard
│   ├── research_session.py       # One bounded research session
│   ├── scheduled_research.py     # Daily/Saturday research + weekly report + digests
│   ├── radar_scan.py             # Bounded radar scan (no API cost)
│   ├── rescore_findings.py       # Recompute quality_score from stored evidence
│   ├── freesound_setup.py        # status / set-key / test for the Freesound key
│   ├── fetch_splice_trends.py    # Capture a Splice chart snapshot
│   ├── telegram_setup.py         # status/set-token/set-chat-id/detect/test
│   ├── research_topics.py        # Topic-strategy helper
│   ├── ai_connection_test.py     # OpenRouter connectivity check
│   ├── overnight_workflow.py     # Legacy full workflow
│   ├── overnight_scheduler.py    # Legacy scheduler helper
│   ├── live_research.py          # Legacy live research
│   ├── test_reports_mock.py      # Report smoke test
│   └── run_overnight.sh          # Legacy cron wrapper
│
├── deploy/                       # systemd units (mirrors of /etc/systemd/system)
│   ├── soundscout-dashboard.service
│   ├── soundscout-research.service
│   ├── soundscout-research.timer  # Mon-Fri + Sun 00:00 IST
│   ├── soundscout-saturday.timer  # Sat 00:00 IST (1-hour session)
│   ├── soundscout-report.service  # morning digest (--digest)
│   └── soundscout-report.timer    # 09:00 IST daily (weekly summary on Sunday)
│
├── data/                         # Configuration (committed except budget.json)
│   ├── research_topics.json      # Genres × resource types + keywords
│   ├── radar_sources.json        # Radar denylist + priority domains + queries
│   ├── live_seeds.json           # Seed URLs for legacy live research
│   └── budget.json               # (runtime) weekly spend store
│
├── searxng/                      # Self-hosted search
│   ├── docker-compose.yml
│   ├── .env                      # (runtime) SearXNG secret — never committed
│   └── config/
│       ├── settings.yml          # (runtime) instance settings — contains a secret
│       ├── settings.yml.example  # Committed template with placeholder
│       └── limiter.toml
│
├── tests/                        # pytest suite — 21 modules, 267 tests
│   ├── test_dashboard_api.py     # API + auth + library + radar endpoints
│   ├── test_radar.py             # Radar policy/parse/discover/dedupe/digest
│   ├── test_search_nl.py         # NL interpretation + ranking
│   ├── test_budget.py            # Weekly budget guard
│   ├── test_security.py          # Rate limiter
│   ├── test_scheduled_research.py# Schedule plan + retries + digests
│   ├── test_research_*.py        # Session/topics/verification/scoring/pipeline
│   ├── test_trends.py            # Splice snapshots
│   ├── test_notify.py            # Notifier + redaction
│   ├── test_telegram_setup.py    # Telegram setup CLI
│   └── ... (see TESTING.md)
│
├── docs/                         # This documentation set
│   ├── DEVELOPMENT_CHECKLIST.md  # Authoritative running development log
│   └── (17 further docs — see README)
│
├── reports/                      # (runtime) generated MD/HTML reports
├── logs/                         # (runtime) run, security and notify logs
├── backups/                      # (runtime) pre-change snapshots — may hold secrets
│
├── README.md                     # Project entry point
├── .env                          # (runtime) secrets — never committed
├── .env.example                  # Committed template
├── .gitignore                    # Excludes secrets, backups, logs, DBs
├── requirements.txt              # requests, Flask
├── requirements-dev.txt          # + pytest
├── pytest.ini                    # testpaths/norecursedirs
├── conftest.py                   # Test isolation (temp budget, radar off)
├── soundscout.db                 # (runtime) SQLite database
└── soundscout.db.bak-*           # (runtime) DB snapshots
```

## Important-file quick reference

| File | Why it matters |
|---|---|
| `app/main.py` | All HTTP surface, auth, spawn endpoints |
| `app/database.py` | Single data layer + migrations |
| `app/research/budget.py` | The ₹100 hard cap |
| `app/radar/sources.py` | The piracy denylist gate |
| `app/research/intelligence.py` | Guarantees no invented metadata |
| `app/templates/index.html` + `app/static/js/app.js` | The entire UI |
| `scripts/scheduled_research.py` | Daily/weekly automation + digests |
| `deploy/*.timer` | The only schedules that exist |

## Directories that must never be committed

`backups/` (plaintext secret copies), `logs/`, `reports/`, `.venv/`,
`soundscout.db*`, `.env`, `searxng/.env`, `searxng/config/settings.yml`.