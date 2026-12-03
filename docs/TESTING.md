# Testing

## Framework & configuration

- **Framework:** pytest 9.2.0 (`requirements-dev.txt`).
- **Config:** `pytest.ini`
  ```ini
  [pytest]
  testpaths = tests
  norecursedirs = backups .venv scripts __pycache__ .pytest_cache
  ```
  `norecursedirs` matters: `backups/` contains copies of old test files that
  would otherwise collide on basename during collection.
- **Fixtures/isolation:** `conftest.py` adds the project root to `sys.path` and
  pins two environment variables so tests are hermetic:
  - `SOUNDSCOUT_BUDGET_FILE` → a throwaway temp file (tests can never write the
    real `data/budget.json`).
  - `SOUNDSCOUT_RADAR_DISABLE=1` → the radar refresh never touches the network.

## Running the tests

```bash
# Full suite (from the project root)
.venv/bin/python -m pytest -q

# Verbose, with the slowest tests listed
.venv/bin/python -m pytest -q --durations=10

# A single module or test
.venv/bin/python -m pytest tests/test_radar.py -q
.venv/bin/python -m pytest tests/test_dashboard_api.py::RadarApiTests -q
```

## Current results

| Metric | Value |
|---|---|
| Test modules | **22** (`tests/test_*.py`) |
| Tests passing | **284** |
| Failures | **0** |
| Wall time | **~2 seconds** (fully offline) |
| Warnings | 437 (predominantly `datetime.utcnow()` deprecation notices from stdlib usage) |

**No coverage tool is configured** (no `pytest-cov`), so a coverage percentage is
**not verified**. Confidence comes from the breadth of the modules below plus
live verification performed after each change.

## Test modules and what they cover

| Module | Covers |
|---|---|
| `test_sound_sources.py` | External sound-search URL building: Freesound/Looperman URLs, query preservation, encoding of special characters, empty query, unknown-site rejection, the quick-search categories, and that no API key/secret is involved |
| `test_dashboard_api.py` | Dashboard JSON API incl. auth (401), findings, NL search, trends, **library CRUD**, **radar endpoints + watchlist + developers**, `top_creators`, **`/api/sound-sites` (sources, categories, query preservation)**, **quality re-scoring (dry-run + idempotent apply)** |
| `test_radar.py` | Radar source denylist (`is_denied` / `is_fetchable` / `is_priority`), deterministic parsing (formats/OS/price/discount/version/status/category/genre), `clean_name`, `detect_article`, relevance scoring, offline discovery with fake searcher/extractor, dedupe + update detection, filters (kind/status/free/genre/category/q/since/articles), watchlist + update alerts, stats, digest text, and the offline kill-switch |
| `test_search_nl.py` | NL interpretation, ranking, the signal gate, new resource types |
| `test_search.py` | Search-backend behaviour |
| `test_searxng.py` | SearXNG client |
| `test_budget.py` | Weekly budget store, pricing, guard, `BudgetExceededError` |
| `test_openrouter_client.py` | LLM client, retries, key redaction |
| `test_notify.py` | Notifier channels, never-raise guarantee, secret redaction |
| `test_telegram_setup.py` | Telegram setup subcommands (synthetic tokens only) |
| `test_security.py` | Login rate limiter + security logging |
| `test_research_session.py` | Session loop, rounds, stop flag, progress, history |
| `test_research_topics.py` | Topic strategy loading/selection |
| `test_research_verification.py` | URL validation/normalisation/reachability |
| `test_research_scoring.py` | Relevance/freshness/rank scoring |
| `test_research_pipeline.py` | Pipeline persistence + report generation |
| `test_pipeline_intelligence.py` | Vocabulary normalisation in the pipeline |
| `test_intelligence.py` | Vocabulary + quality-score logic |
| `test_trends.py` | Splice parsing, snapshot storage, `has_previous`/`is_new`/`wow` |
| `test_reports_daily.py` | Daily report generation |
| `test_scheduled_research.py` | Schedule plan (weekday vs Saturday), retries, digests |
| `test_database_priority3.py` | Bookmark, sessions, history helpers |

## Testing conventions

- **Mocked, not live.** API calls, search and page fetches are faked; the suite
  spends **₹0** and needs no network.
- **Temp databases.** Tests that need a DB use `tempfile` paths, or the shared
  temp DB set up at import time in `test_dashboard_api.py`.
- **Add API tests inside `test_dashboard_api.py`.** A new module that does
  `import app.main` *without* first pointing `SOUNDSCOUT_DB` at a temp file will
  instantiate (and write to) the real database — this has happened once before.
- **Radar/network side effects** are disabled via `SOUNDSCOUT_RADAR_DISABLE=1`.

## Manual verification performed (not automated)

Beyond the suite, changes were verified live:

- HTTP checks against the running dashboard and the public HTTPS URL.
- Browser checks at 1920/1440/1280/1024/768/390/375 confirming no horizontal
  overflow.
- Real bounded runs: a research session (measured ≈₹2.28), a radar scan
  (56→72 items across runs, 0 denied domains), Splice snapshot capture, and
  Telegram digest delivery.

## Not verified

- Coverage percentage (no coverage tool).
- Load/concurrency behaviour beyond single-flight locking.
- Behaviour on Python versions other than 3.12.