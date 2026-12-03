# API Integrations

Every external service the project talks to, how it is called, and how failures
and costs are handled. Secrets are referenced by environment-variable **name**
only — never values.

---

## 1. SearXNG (primary search)

| Field | Value |
|---|---|
| Provider | Self-hosted SearXNG (Docker Compose) |
| Purpose | Meta-search for research topics and radar queries |
| Client | `app/websearch/searxng.py` (`SearXNGSearch.search`) |
| Endpoint | `GET {SEARXNG_URL}/search?format=json` |
| Default URL | `http://127.0.0.1:8888` (loopback only) |
| Config | `SEARXNG_URL` env var; instance config in `searxng/config/settings.yml` |
| Auth | None (bound to loopback) |
| Rate limits | No published limit — it is a local instance |
| Cost | Free (self-hosted) |
| Requires | `search.formats` must include `json` in the instance settings |
| Failure handling | Search errors are caught per query and counted; the caller falls through to the DuckDuckGo fallback chain (`app/websearch/search.py::FallbackSearch`) |

## 2. DuckDuckGo (search fallback)

| Field | Value |
|---|---|
| Provider | DuckDuckGo (HTML/JSON scraping, no official API key) |
| Purpose | Automatic fallback when SearXNG fails |
| Client | `app/websearch/search.py` (`DuckDuckGoSearch`) |
| Auth | None |
| Cost | Free |
| Rate limits | **Not verified** — undocumented; treated as best-effort |
| Failure handling | Raises `SearchError`/`SearchBlocked`; the fallback chain reports which backend was blocked and continues |

## 3. OpenRouter (LLM)

| Field | Value |
|---|---|
| Provider | OpenRouter (`https://openrouter.ai/api/v1`) |
| Purpose | Classify + score each discovery into structured music-intelligence fields |
| Client | `app/ai/openrouter_client.py`, used by `app/ai/research_pipeline.py` |
| Endpoint | `POST /chat/completions` (JSON response format) |
| Auth | `OPENROUTER_API_KEY` (Bearer) |
| Model | `OPENROUTER_MODEL`, default `deepseek/deepseek-v4.1-flash` |
| Base URL | `OPENROUTER_BASE_URL`, default `https://openrouter.ai/api/v1` |
| **Cost** | **Charged per call.** Measured: one 15-minute weekday run ≈ 50 calls ≈ $0.0244 ≈ **₹2.28**; a full week ≈ **₹18–20** |
| **Budget control** | `app/research/budget.py` — hard **₹100/week** cap (`SOUNDSCOUT_WEEKLY_BUDGET_INR`, default 100; `SOUNDSCOUT_USD_INR`, default 93.08). `OpenRouterClient.guard` raises `BudgetExceededError` once exhausted; the store is JSON at `data/budget.json` keyed by IST ISO week, auto-resetting |
| Rate limits | Provider-side; client retries with backoff |
| Failure handling | Empty/`null` content retried (`empty_retries`), then the result is skipped. Non-2xx raises a clean error that the session records and continues past |
| Cost accounting detail | Spend is computed from each response's `usage` token counts × hardcoded per-model pricing, with a conservative length-based estimate as fallback when `usage` is absent |

The **radar never calls this API** — its parsing is deterministic — which is why
radar scans add ₹0 to the budget.

## 4. Telegram Bot API (notifications)

| Field | Value |
|---|---|
| Provider | Telegram (`https://api.telegram.org`) |
| Purpose | Daily + weekly digests; radar/trends/plugin sections |
| Client | `app/notify.py` (`Notifier._send_telegram`) |
| Endpoint | `POST /bot<TOKEN>/sendMessage` |
| Auth | `TELEGRAM_BOT_TOKEN`, destination `TELEGRAM_CHAT_ID` |
| Setup | `scripts/telegram_setup.py` (`status`, `set-token`, `set-chat-id`, `detect-chat-id`, `test`) — token read via `getpass`, never via argv |
| Cost | Free |
| Rate limits | Telegram documents ~30 messages/second to different chats, ~1/second per chat. **Not enforced client-side** (volume is a handful of messages per day) |
| Failure handling | `Notifier.send()` **never raises** — a broken notification cannot abort a run; failures are logged with secrets redacted by `redact_secrets()` |
| Direction | **Outbound only.** No bot commands are implemented (no polling/webhook); see KNOWN_ISSUES |

## 5. SMTP email (implemented, not used for reports)

| Field | Value |
|---|---|
| Purpose | Optional alternate notification channel |
| Client | `app/notify.py` (`Notifier._send_email`) |
| Auth | `SOUNDSCOUT_SMTP_HOST/PORT/USER/PASSWORD`, `SOUNDSCOUT_EMAIL_FROM/TO` |
| Status | Wired but **reports are Telegram-only** — `_report_notifier()` strips SMTP/email env before sending |
| Failure handling | Same never-raise guarantee as Telegram |

## 6. Splice (chart snapshots)

| Field | Value |
|---|---|
| Provider | Splice (public server-rendered chart pages) |
| Purpose | "Trending" pack/label charts → `trend_snapshots` |
| Client | `app/trends/splice.py`, `scripts/fetch_splice_trends.py` |
| Method | HTML fetch + parse of publicly rendered chart pages only |
| Auth | None |
| Cost | Free |
| Rate limits | **Not documented.** Fetched once per weekly run |
| Failure handling | Best-effort: exits non-zero and stores **nothing** if the fetch fails; the digest then states no verified chart data is available. Rankings are never invented |

## 7. Content sources (page fetches)

| Field | Value |
|---|---|
| Purpose | Reading release/announcement/product pages for research + radar |
| Client | `app/websearch/extract.py` (`PageExtractor`) |
| Auth | None (public pages) |
| Rate limiting | Research: sequential fetches within a bounded round. Radar: `fetch_delay` (default 0.25s) between page fetches plus a hard `max_pages` cap |
| Cost | Free |
| Failure handling | 403/timeouts are counted as errors and skipped; radar items fall back to search-snippet text so a single blocked page never aborts a scan |
| **Denylist** | `app/radar/sources.py::is_denied` blocks piracy/warez brands before any fetch. No scrapers exist for those domains |

## 8. Freesound / Loopmasters / Splice / Looperman (deep links)

| Field | Value |
|---|---|
| Purpose | "Find free & licensed sounds" launcher — opens the official catalogue search in a new tab |
| Method | Browser deep-link only (`window.open`). **The server never calls these** and never scrapes or downloads from them |
| Cost | Free (the user browses on their own account) |
| URLs | `freesound.org/search/?q=`, `loopmasters.com/search?q=`, `splice.com/sounds/search?q=`, `looperman.com/loops/search?query=` (all four verified to return HTTP 200) |

---

## Cost summary

| Service | Cost | Bounded by |
|---|---|---|
| SearXNG / DuckDuckGo | ₹0 | — |
| Page fetches | ₹0 | `max_pages`, `fetch_delay` |
| Splice | ₹0 | one weekly fetch |
| Telegram | ₹0 | — |
| Deep links | ₹0 | user's browser |
| **OpenRouter** | **≈₹18–20/week measured** | **hard ₹100/week guard** |

The only billable integration is OpenRouter, and it is the only one guarded by a
hard spend limit.