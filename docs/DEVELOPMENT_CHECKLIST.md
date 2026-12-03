# SoundScout AI — Persistent Development Checklist

Last updated: 2026-12-03 (UTC)
Project: `/opt/soundscout-ai`  ·  Domain: https://soundscoutai.tech  ·  VPS: 189.72.191.223

Update this file after each meaningful milestone. On "Resume SoundScout AI
development", read this file + the `soundscout-ops` skill, verify the live
state, and continue from the exact next unfinished task.

NOTE (2026-12-03): the user asked to defer the remaining Priority 1 items
(confirm key revoked, confirm password rotated, Tailscale-only restriction) and
work the other priorities first. Priority 1 will be finished LAST.

---

## PRIORITY 1 — Security and private access  (DEFERRED to last, per user)

Status: PARTIAL — the remaining items are blocked on the user / their PC and
have been explicitly deferred to the end.

- [x] **Close direct public exposure of the admin UI.** Flask now binds
  loopback only (`DASHBOARD_HOST=127.0.0.1`; unit pins it). Verified:
  `http://189.72.191.223:8000/health` is now connection-refused; Caddy is the
  only entry point. (Was previously reachable over plain HTTP on :8000.)
- [x] **Login rate limiting.** Per-client-IP sliding window
  (`app/security.py` `LoginRateLimiter`). Defaults: 10 failures / 300 s window
  / 900 s lockout. Returns HTTP 429 + `Retry-After`. Verified live: 10×401 then
  429 on the public path; other IPs unaffected.
- [x] **Failed + successful login logging, safe rotation.**
  `logs/security.log`, rotating at 1 MB × 5 backups. Records event/ip/user only;
  never passwords or keys. Verified live.
- [x] **HTTPS + renewal.** Caddy auto-HTTPS; cert CN=soundscoutai.tech valid
  2026-12-03 → 2027-03-03; renewal is Caddy's built-in (~30 d before expiry).
- [x] **OpenRouter key works.** `scripts/ai_connection_test.py` → key VALID,
  accepted by OpenRouter (free `GET /key`, no credits used).
- [ ] **Confirm the previously-exposed OpenRouter key was REVOKED.**
  Needs the user: check https://openrouter.ai/keys that the old (screenshot-
  exposed) key no longer exists. Cannot be verified from the VPS.
- [ ] **Confirm Basic Auth password was rotated** away from the exposed value.
  Login itself verified working (200 with creds / 401 without). Needs user
  confirmation that the current password differs from the leaked one.
- [ ] **Tailscale-only access (final step) — BLOCKED.** Requires the user's PC
  enrolled in Tailscale and access verified BEFORE disabling public access.
  Current tailnet: `srv2234269` (100.127.193.39) + `iphone182` (100.71.52.76).
  PC not present yet. Do NOT disable public access until the user confirms.

## PRIORITY 2 — Smarter AI research  (implemented; verification largely done)

- [x] No automatic research: crontab has no research job; no systemd timers;
  `next_run_at` always NULL. Session starts only on explicit user action.
- [x] `scripts/research_session.py` bounded by `--rounds`/`--duration`;
  flock single-flight; Stop = DB flag `research_status.stop_requested`.
- [x] Dashboard Start/Stop (`POST /api/run` / `/api/stop`) verified.
- [x] Live 3-round dashboard session completed 2026-12-03 17:06–17:08
  (run_id `46686f0e40e8`, 3 rounds, status Completed).
- [x] Full suite green: **118 tests pass**.
- [ ] Optional: one more small controlled live session at final sign-off.

## PRIORITY 3 — Better dashboard UI  (CURRENT PRIORITY — mostly implemented)
Implemented this session and verified live:
- [x] **Live research progress** — polling (2–3 s) drives state badge, round,
  topic, category, phase, all session counters, elapsed time, rounds table.
- [x] **Search & filtering** — keyword, category (grouped Genres / Resource
  types), discovery date, free/paid/freemium, **verified status**, **max price**,
  **bookmarked-only**, min relevance, and sort (relevance / newest / cheapest).
- [x] **Bookmarks/favourites** — additive `bookmarked` column; `POST /api/bookmark`
  toggles/sets (no duplicates possible — it's a flag on the finding row); a
  "Bookmarked" section + "Bookmarked only" filter + status tile.
- [x] **Recently discovered feed** — "New discoveries (today)" section.
- [x] **Research history** — "Research Sessions" table (per run_id: start/end,
  state, rounds, found, saved, dup, errors, trigger) + collapsible topics list,
  plus the existing daily-history table.
- [x] **Mobile-friendly** — filters stack full-width, single-column cards, no
  horizontal overflow (verified at 390 px: scrollWidth == innerWidth).
- Tests: 130 pass (added `tests/test_database_priority3.py` + API tests).
- Verified live via `/api/sessions`, `/api/findings?verified=1|bookmarked=1|max_price=`,
  `/api/bookmark` round-trip, and a rendered screenshot at iPhone width.

Remaining polish (optional, non-blocking): user visual confirmation on their
actual iPhone; consider a progress bar and per-round live refresh tuning.

**UI refresh (2026-12-03, Splice-inspired).** `style.css` rebuilt as a dark
design system: near-black surfaces with soft borders and rounded cards, glassy
sticky nav, gradient logo/hero/buttons, stat tiles, pill status badges, tag
chips, hover-lift finding cards. Added a hero section and wrapped the logo in a
gradient `<span>` in `index.html`. All element IDs / JS hooks preserved; 159
tests still pass; verified at desktop and 390px with no horizontal overflow.
Backup: `backups/pre_ui_refresh_*`.

## PRIORITY 4 — Automated reports  (ENABLED 2026-12-03; Telegram creds = rotation pending)

User confirmed 2026-12-03: enable the schedule as-is and use Telegram for
notifications.

- [x] **ENABLED** — `soundscout-research.timer` is `enabled` + `active`; first
  automated run 2026-12-04 00:00 IST. Settings: 3 rounds, 60 min max, retries=2,
  no overlap, finish by 09:00 IST. Disable with
  `systemctl disable --now soundscout-research.timer`.

- [x] **Scheduler** — `scripts/scheduled_research.py` runs ONE bounded session
  (same single-flight path as the dashboard), then builds the daily report and
  notifies. `deploy/soundscout-research.{service,timer}` fire it at 00:00 IST
  (`OnCalendar=*-*-* 00:00:00 Asia/Kolkata`, `Persistent=true`). Timer is
  installed but `disabled`/`inactive` — nothing runs yet.
- [x] **Bounded + no overlap** — finite session (rounds + duration); the session's
  flock prevents overlapping runs; a locked run exits without retrying.
- [x] **Deadline** — stops trying after 09:00 IST (or `--max-minutes` if started
  later), matching "finish by 9 AM IST".
- [x] **Retry with a hard limit** — `--retries` (default 2) + backoff; never
  infinite; config errors and locks are not retried.
- [x] **Failure logging / schedule monitoring** — per-attempt log to
  `logs/schedule_<IST date>.log`; failures also land in `research_runs` /
  `research_status.last_run_state`.
- [x] **Daily report** — structured Markdown + HTML: best discoveries (ranked),
  free vs paid/freemium, sample packs / presets / plugins / tutorials, per-genre
  sections, full ranked table with source URLs, price, free status, relevance,
  verified, and a License column (shows "—" until license data exists — never
  invented).
- [x] **Weekly report** — `generate_weekly_report` over the last 7 IST days.
- [x] **Notifications** — `app/notify.py` supports Telegram AND email (SMTP),
  chosen by configuration; with none configured it is a safe no-op that logs the
  message. Never raises. Notify on daily-report-ready and on failure/give-up.
- [x] **Daily notification carries the BEST DISCOVERIES** (2026-12-03 later). The
  Telegram/email daily message now embeds a ranked "Best discoveries" block
  (top 5 by deterministic quality score, then relevance) showing title,
  free/paid, price, genre and source URL — not merely a count. Tunable with
  `--summary-top-n`. Verified live: `delivered: True` via telegram.
- [x] **Weekly report is deliverable** (2026-12-03 later).
  `scripts/scheduled_research.py --weekly` generates
  `soundscout_weekly_<day>.{md,html}` and sends a "Best discoveries" summary via
  Telegram/email WITHOUT running a research session. Units added:
  `deploy/soundscout-weekly.{service,timer}` (Sunday 09:00 IST). NOT installed /
  NOT enabled — awaiting the user's explicit schedule approval.
- Tests: 178 pass (added `SummaryAndWeeklyTests`).
- [x] Verified end-to-end: a bounded live run wrote 2 findings to a throwaway DB
  and produced a correct structured daily report (rc=0).
- Tests: 146 pass (added reports/notify/scheduler suites).

ENABLED (2026-12-03). Telegram channel chosen; add `TELEGRAM_BOT_TOKEN` +
`TELEGRAM_CHAT_ID` to `.env` to activate it (until then the notifier logs only).
Disable the schedule any time with `systemctl disable --now soundscout-research.timer`.

### Telegram setup (2026-12-03, BLOCKED on the user's token rotation)

The previously shared bot token is treated as compromised and was NOT reused; it
was never written to `.env` (which still holds only the OpenRouter + dashboard
values, mode 0600). The setup is ready and waiting on a BotFather-rotated token.

- [x] `scripts/telegram_setup.py` (new) — the chat-id detection script and the
  secure credential path in one tool:
  `status` (prints set/unset + char counts, never values), `set-token`
  (hidden `getpass` prompt → format check → `getMe` verification → atomic `.env`
  write at mode 0600), `set-chat-id`, `detect-chat-id [--write] [--chat-id]`
  (`getUpdates`, lists every chat that messaged the bot with its last text/date),
  `test` (sends one message through `app.notify.Notifier` and reports
  `delivered`).
- [x] `app/notify.py` — every notify-log line now passes through
  `redact_secrets()`, so a bot token cannot reach `logs/notifications.log` even
  when an exception message carries the request URL.
- [x] Tests: `tests/test_telegram_setup.py` (new, 11) + 2 redaction tests in
  `tests/test_notify.py`; suite = **172 pass**.
- [ ] PENDING (user): rotate in BotFather → run
  `.venv/bin/python scripts/telegram_setup.py set-token` → `detect-chat-id --write`
  → `test`. The token must never be pasted into chat.
- [x] Confirmed the dashboard + both units were untouched by this work
  (`/api/status` HTTP 200, `soundscout-dashboard` + `soundscout-research.timer`
  active, no restart needed — the dashboard does not import `app/notify.py`).

## PRIORITY 5 — Music intelligence  (IMPLEMENTED & VERIFIED)

- [x] **Vocabulary module** `app/research/intelligence.py`: fixed genre list
  (UK Garage/UK Bass/Dubstep/Riddim/Trap/Baile Funk), sound categories, and the
  14 sound-character tags. Normalisers drop anything outside the vocabulary, so
  the model cannot invent a tag/category.
- [x] **Never-invent rule enforced in code**: unstated licence, price, sample
  count, formats, commercial-use and royalty-free values normalise to
  empty/`unknown`/`None` — never guessed. Verified live: a real finding saved
  with `license=""`, `commercial_use="unknown"`, `sample_count=NULL`.
- [x] **Sample-pack intelligence**: `findings` gained additive columns `genre`,
  `sound_category`, `tags`, `producer`, `formats`, `sample_count`, `license`,
  `commercial_use`, `royalty_free`, `quality_score` (all default empty/unknown).
- [x] **Quality score**: computed deterministically from evidence (verified +
  stated licence/formats/sample-count/royalty-free/producer + relevance) — not
  model-fabricated.
- [x] **Pipeline** asks the model for the new fields and normalises them; the
  target's genre/resource type are authoritative for the round. Persist wired
  through the pipeline, the session runner and the legacy runner.
- [x] **Reports** rank table + bullets show Genre, Sound category, Tags, Quality
  and Licence; **dashboard** cards show tag chips, quality, genre/sound, formats,
  sample count, producer, licence; new filters `tag`, `genre`, `sound_category`,
  `min_quality` and `sort=quality`.
- [x] Verified end-to-end with a bounded live run (producer extracted; unstated
  fields left blank) and a rendered mobile screenshot (tag/licence chips).
- Tests: 159 pass (added `test_intelligence.py`, `test_pipeline_intelligence.py`,
  report assertions).

Note: the 57 pre-existing findings predate P5 and so have empty intelligence
fields — they were NOT back-filled (that would mean inventing data). New
findings populate automatically from the nightly run onward.

---

## Resume point (exact)

Current priority: **All five priorities implemented.** P1's remaining items are
deferred to last (per the user). P5 (music intelligence) is done and verified.
P4's outreach upgrade (best-discoveries in the daily message + a deliverable
weekly report) was finished 2026-12-03.

### Session 2026-12-03 (later) — verification + P4 gaps closed
Audited live state: dashboard APIs 200; Caddy cert valid 2026-12-03 → 2027-03-03
(auto-renew); public :8000 refused; `soundscout-research.timer` enabled+active,
next fire 2026-12-04 00:00 IST; Telegram configured and delivering. Full suite:
**178 pass**. Closed two real P4 gaps (daily best-discoveries summary; weekly
report delivery). SECURITY finding: two plaintext `.env` backups under
`backups/pre_security_20261203_171606/.env.backup` and
`backups/pre_dashboard_20261203_141815/.env` hold the LIVE OpenRouter key +
dashboard password (mode 0600, root-only; no git repo). `.gitignore` tightened to
ignore `.env.*` and `backups/**/.env*`. **Recommend deleting those two backup
files after key/password rotation.**

P1 confirmations from this session's inspection: the OpenRouter key in `.env` is
UNCHANGED from the 14:18 backup and the dashboard password is UNCHANGED from the
17:16 backup ⇒ **neither has been rotated yet** — both still require the user.
Tailnet still `srv2234269` + `iphone182` only; the PC is not enrolled ⇒
Tailscale-only access still BLOCKED.

Next actionable tasks, in order:
1. User decision: approve the schedule. The daily timer
   (`soundscout-research.timer`, 00:00 IST) is already enabled; the weekly timer
   (`soundscout-weekly.timer`, Sunday 09:00 IST) is present in `deploy/` but NOT
   installed. Enable the weekly with:
   `cp deploy/soundscout-weekly.{service,timer} /etc/systemd/system/ && systemctl daemon-reload && systemctl enable --now soundscout-weekly.timer`
2. User: rotate the exposed OpenRouter key (openrouter.ai/keys) and the dashboard
   Basic Auth password; then delete the two secret-bearing backups above.
3. LAST: Tailscale-only restriction once the PC is enrolled and access verified.
4. Optional polish: none blocking.

## Files changed — 2026-12-03 (later, P4 summary/weekly)
- `scripts/scheduled_research.py` — `_ranked_findings`, `_best_discoveries_text`,
  `run_weekly`, `--weekly` and `--summary-top-n`; daily notification now embeds
  the best discoveries.
- `deploy/soundscout-weekly.service`, `deploy/soundscout-weekly.timer` (new).
- `.gitignore` — ignore `.env.*` and `backups/**/.env*`.
- `tests/test_scheduled_research.py` — `SummaryAndWeeklyTests`.
- Backup: `backups/pre_p4_summary_20261203_181524/`.

## Files changed — Priority 5 (music intelligence)
- `app/research/intelligence.py` (new) — vocabulary + safe normalisers + quality score.
- `app/database.py` — 10 additive columns; `insert_finding` extended; `query_findings`
  gained `tag`/`genre`/`sound_category`/`min_quality` + `sort=quality`.
- `app/ai/research_pipeline.py` — richer prompt; normalise + persist new fields.
- `app/research/session.py`, `app/research_runner.py` — persist new fields.
- `app/reports.py` — Genre/Sound/Tags/Quality/Licence in reports.
- `app/templates/index.html`, `app/static/js/app.js`, `app/static/css/style.css`
  — tag chips + intelligence in cards, `tag` filter, quality sort.
- `tests/test_intelligence.py`, `tests/test_pipeline_intelligence.py` (new).
- Backup: `backups/pre_priority5_20261203_174104/`.

## Files changed — Priority 4 (automated reports)
- `app/reports.py` — configurable `reports_dir`; structured `generate_daily_report`
  and `generate_weekly_report` (+ sectioning/rendering helpers). Legacy methods kept.
- `app/notify.py` (new) — Telegram + SMTP notifier, config-driven, never raises.
- `app/database.py` — `get_findings_between(start, end)`.
- `scripts/scheduled_research.py` (new) — bounded session + retry + report + notify.
- `deploy/soundscout-research.service` + `.timer` (new; installed, DISABLED).
- `.env.example` — notification + reports-dir vars.
- `tests/test_reports_daily.py`, `tests/test_notify.py`,
  `tests/test_scheduled_research.py` (new).
- `scripts/telegram_setup.py`, `tests/test_telegram_setup.py` (new, 2026-12-03) —
  Telegram credential/chat-id setup; `app/notify.py` gained `redact_secrets()`.

## Files changed — Priority 3 (dashboard UI)
- `app/database.py` — additive `bookmarked` column; `verified`/`bookmarked`/
  `max_price`/`sort` filters in `query_findings`; `set_bookmark`,
  `toggle_bookmark`, `count_bookmarked`, `get_sessions`.
- `app/main.py` — `/api/findings` new params; `POST /api/bookmark`;
  `/api/sessions`; `bookmarked` in `/api/status` totals.
- `app/templates/index.html` — new filter controls, Bookmarked section, status
  tile, Research Sessions table.
- `app/static/js/app.js` — grouped category options, bookmark toggle, sessions
  render, extended filters.
- `app/static/css/style.css` — bookmark button, card actions, mobile polish.
- `tests/test_database_priority3.py` (new), `tests/test_dashboard_api.py` (+tests).
- Backup: `backups/pre_priority3_20261203_172054/`; DB backup
  `backups/pre_priority3_*_soundscout.db`.

## Files changed — Priority 1 (earlier this session)
- `app/security.py` (new) — rate limiter + security logging.
- `app/main.py` — auth guard wired to limiter/logging; loopback bind default.
- `scripts/dashboard_server.py` — loopback bind default.
- `deploy/soundscout-dashboard.service` — synced to installed unit + host pin.
- `/etc/systemd/system/soundscout-dashboard.service` — added `DASHBOARD_HOST`.
- `.env.example` — documented hardening vars.
- `tests/test_security.py` (new), `tests/test_dashboard_api.py` (+429 test).
- Backup: `backups/pre_security_20261203_171606/`.

## Session 2026-12-04 — budget guard, schedule split, richer Telegram

SCHEDULE (both timers verified active):
- Daily research `soundscout-research.timer` — 00:00 IST every day. Weekdays &
  Sunday run **15 min / 3 rounds**; **Saturday runs a single 60 min / 6 rounds**
  session that REPLACES the 15-min one (never both). Plan is chosen in
  `scheduled_research.py::_scheduled_plan` (weekday==5 -> Saturday).
- Weekly report `soundscout-weekly.timer` — **Sunday 09:00 IST**, Telegram-only.
  Units: `deploy/soundscout-weekly.{service,timer}` (installed + enabled
  2026-12-03, compiled OK).

WEEKLY BUDGET GUARD (new `app/research/budget.py`):
- Hard cap **₹100/week** (`SOUNDSCOUT_WEEKLY_BUDGET_INR`, USD via `SOUNDSCOUT_USD_INR`
  default 93.08; optional `SOUNDSCOUT_WEEKLY_BUDGET_USD` override). Bucket =
  IST ISO week in `data/budget.json`; resets automatically each week.
- Spend is computed from OpenRouter's per-call `usage` tokens (exact), with a
  conservative length fallback if missing. Model pricing hardcoded from
  OpenRouter `/models` (`deepseek/deepseek-v4.1-flash`: $0.0505/M in, $0.48/M out).
- Enforcement: `OpenRouterClient.guard` refuses calls once exhausted
  (`BudgetExceededError`); the pipeline re-raises it; the session stops cleanly
  (state Stopped, `budget_exhausted=True`) and `scheduled_research.py` also
  pre-checks before starting. Session entry `research_session.py` enables it by
  default (`--no-budget` to disable).
- **Measured**: one real 15-min weekday run = 50 calls, 89,020 prompt + 41,554
  completion tokens = **$0.0244 ≈ ₹2.28**. Full week (6×15min + 1×60min)
  ≈ **₹18–20/week** — comfortably under ₹100. (Empty-content retries inflate the
  call count ~4× per bad page; still cheap.)

TELEGRAM (Telegram-only; email explicitly stripped via `_report_notifier()`):
- Daily digest now carries title, genre, category, relevance+quality score and
  the direct source URL per discovery, plus a summary line and API usage/budget
  remaining. Verified: `delivered via ['telegram']`.
- Weekly digest same, Sunday 09:00 IST. Verified live: generated
  `reports/soundscout_weekly_2026-12-04.{md,html}` and delivered.

DASHBOARD: unchanged this session (audit only; redesign proposed, not built).

Tests: **197 pass** (added `tests/test_budget.py`: cost/estimation, week rollover,
budget enforcement, guard, schedule plan). `conftest.py` pins a temp
`SOUNDSCOUT_BUDGET_FILE` so tests never touch real spend.

## Files changed — 2026-12-04 (budget + schedule)
- `app/research/budget.py` (new) — weekly budget store + pricing + guard error.
- `app/ai/openrouter_client.py` — token `usage` accumulation + `guard`.
- `app/ai/research_pipeline.py` — propagate `BudgetExceededError`.
- `app/research/session.py` — budget param, per-round spend recording, hard stop.
- `scripts/research_session.py` — construct `WeeklyBudget` (budget on by default).
- `scripts/scheduled_research.py` — `_scheduled_plan` (Sat 60m), budget precheck,
  richer discoveries, budget line in digests, Telegram-only report notifier.
- `deploy/soundscout-research.service` — no hardcoded duration (weekday logic).
- `deploy/soundscout-weekly.{service,timer}` — weekly report (Sunday 09:00 IST).
- `conftest.py`, `tests/test_budget.py` (new), `tests/test_scheduled_research.py`.
- Backup of units: `backups/pre_schedule_20261203_182847/`.

## Session 2026-12-04 — premium dashboard redesign (Phase 4)

Delivered a full premium, mobile-first SaaS redesign of the dashboard. All
endpoints, auth, HTTPS, DB schema and research functionality preserved; only the
frontend (3 files) + one ADDITIVE read-only endpoint changed.

- **New additive endpoint** `GET /api/stats` (main.py) → `{genres, categories,
  quality (5 buckets), activity (30d), weekly_spend}`. DB gained read-only
  `count_by_genre()` and `quality_histogram()`. No existing endpoint altered.
- **`index.html`** — sticky top bar (logo + Overview/Discoveries/Sessions/Reports
  + New-research CTA) with a hamburger nav on mobile; KPI strip (Total / New
  today / Bookmarked / Avg quality / API budget-week); live-session card with a
  real progress bar; three charts (Genre distribution, Quality distribution,
  Research activity); controls; discoveries (search + collapsible advanced
  filters + active-filter chips); sessions; reports; toast. Every JS-referenced
  ID preserved; new IDs added.
- **`style.css`** — refined dark design system (layered surfaces, gradient
  accents), **genre colour-coding** (--g-ukg/ukb/dub/rid/trap/baile), chart
  styles, sticky-header tables, skeletons, toast, responsive nav + mobile
  breakpoints. `prefers-reduced-motion` respected.
- **`app.js`** — KPI + live progress rendering, hand-rolled SVG charts (no
  dependency), genre-accent discovery cards, active-filter chips with remove,
  filters auto-apply on change, toast on bookmark, loading/empty states.
- **Verified**: node `--check` OK; `pytest` **197 pass**; `/api/stats` 200; page
  renders; screenshots at 1360px and 390px (no horizontal overflow, scrollWidth
  == innerWidth). Filters open + a `free` filter returned 20 cards + chips; mobile
  nav toggles. Live HTTPS site still 200. Fixed a real mobile bug: search input
  inherited a 240px flex-basis height in the column layout.
- Backup: `backups/pre_premium_ui_20261203_184248/` (index.html/app.js/style.css).

Note: the quality histogram shows one tall 0–2 bar because the 57 pre-P5 rows
have `quality_score = 0`; new findings populate the higher buckets. Not a bug.

## Files changed — 2026-12-04 (dashboard redesign)
- `app/templates/index.html`, `app/static/js/app.js`, `app/static/css/style.css`.
- `app/main.py` (additive `/api/stats` + `_weekly_budget_summary`),
  `app/database.py` (`count_by_genre`, `quality_histogram`).
- Backup: `backups/pre_premium_ui_20261203_184248/`.

### UI polish pass (2026-12-04, after "looks ugly/confusing" feedback)
The single-scroll page was **~20,700 px tall** (every section + up to 100 finding
cards rendered at once) — the real cause of the confusion. Fixed by:
- **Tabbed layout**: Overview / Research / Discoveries / Sample packs / History —
  one panel visible at a time (`.tab-panel` + `data-tab` links + `switchTab()`);
  hash-routed so `#packs` deep-links. Page height dropped to ~1,800 px.
- **Capped lists**: Discoveries "Saved findings" 24 at a time + "Show more" +
  `(n of N)` count; packs likewise; New-today 6; bookmarked 8.
- **Compact live card**: 6 key tiles + a "More details" `<details>`.
- Chart/label fixes: activity bars width-capped with value labels (a single day no
  longer renders as a giant block); progress label de-duplicated ("done — done" →
  "done"); internal `limit` param no longer leaks into the filter chips; mobile
  nav dropdown made opaque.
Files: `index.html`, `app.js`, `style.css` (IDs preserved).

## Session 2026-12-04 — Phase 6: Sample Pack Intelligence + Splice Trends

New dashboard section "Sample packs" (nav + section) with two parts, plus a
weekly-report trends block. Additive only — no existing endpoint/schema/auth/
schedule/budget changed.

- **Sample Pack Intelligence** — `GET /api/samplepacks` (additive) = the findings
  view restricted to sound-library categories (`SOUND_LIBRARY_CATEGORIES`) or rows
  with a sample_count, with filters: q, pack_type, genre, creator, price, date,
  max_price, min_quality, bookmarked, sort. Cards reuse the discovery card.
  Legitimate sources only (Splice, official creators, marketplaces, free/
  royalty-free libraries); unverified/unauthorised sources are NOT fetched.
- **Splice Weekly Trends** — `app/trends/splice.py` fetches Splice's **official**
  public charts (`/sounds/charts/packs` + `/labels`, server-rendered) and parses
  rank, name, creator, samples, presets, and Splice's OWN up/down movement. Stored
  as dated snapshots in the additive `trend_snapshots` table. `GET /api/trends`
  returns the latest snapshot + week-over-week movement + a clearly-labelled
  keyword "genre spotlight". Nothing is invented: with no snapshot the UI says so.
- **Collector** — `scripts/fetch_splice_trends.py` (best-effort; exits 1 if no
  data, stores nothing). Captured real data: 50 packs + 50 labels for 2026-12-04.
- **Weekly report** — the Sunday Telegram digest now includes a
  "Sample Pack & Sound Trends" block (top trending packs + movement + genre
  spotlight). `run_weekly` refreshes the snapshot first (best-effort).
- **UI** — new `#packs` section: search + advanced filters (pack type/genre/
  creator/price/date/max price/min quality/bookmarked) + pack cards; trends list
  with rank, creator, sample count, ↑/↓ movement, score; genre spotlight.
- Tests: **214 pass** (added `tests/test_trends.py`; +2 API tests).
- Verified: endpoints 200 with real data; screenshots at 1360px & 390px, no
  horizontal overflow; live HTTPS `/api/trends` returns 50 rows.

Honesty notes: only the `/packs` and `/labels` chart paths are publicly
server-rendered (others 404) — no invented per-genre/per-sound rankings; the
"spotlight" is an explicit keyword match. Legitimate-source rule enforced by not
fetching unauthorised sites (KitsforBeats, Audioz, SampleDrive, PluginTorrent,
MagesyPro, Tigus, AMmedial etc.).

### Phase 6 completion pass (2026-12-04)
Closed the spec gaps:
- **Drum loops & percussion + sub/reese** — added `Drum Loops & Percussion` and
  `Sub & Reese Bass` resource types to `data/research_topics.json` +
  `topics.py` fallback, and to `SOUND_LIBRARY_CATEGORIES`, so both are research
  targets and appear in the pack-type filter.
- **Trend rows** now carry a best-effort `genre` (keyword match, `genre_for()`)
  and an `is_new` "new entrant" marker (true only when a previous snapshot
  exists, so the very first capture never claims "new"); `has_previous` added to
  the /api/trends payload. "Sounds gaining popularity week over week" = `wow`.
- **Weekly digest** now also includes "Sample packs discovered this week"
  (`_packs_digest_text`) ranked by quality→relevance with price/free + both scores
  + source links, alongside the Splice trends block.
- Tests: **220 pass** (added genre-label, is_new, and topic-coverage tests).

## Files changed — Phase 6
- `app/trends/__init__.py`, `app/trends/splice.py` (new package).
- `scripts/fetch_splice_trends.py` (new).
- `app/database.py` — additive `trend_snapshots` table; `save_trend_snapshot`,
  `get_trend_dates`, `get_trend_rows`, `get_latest_trends`; `query_findings`
  gained `creator` + `pack_only`; `SOUND_LIBRARY_CATEGORIES`.
- `app/main.py` — additive `/api/samplepacks`, `/api/trends`.
- `scripts/scheduled_research.py` — `_trends_digest_text`, `_refresh_trends`, and
  the trends block in the weekly digest.
- `app/templates/index.html`, `app/static/js/app.js`, `app/static/css/style.css`.
- `tests/test_trends.py` (new), `tests/test_dashboard_api.py` (+2).

## Increment A — layout shell (2026-12-04, approved redesign)

Desktop-first app shell replacing the tabbed layout. Frontend-only (3 files);
auth, HTTPS, endpoints, schema, schedule and ₹100 budget untouched. Backup:
`backups/pre_shell_*`.

- **Shell**: fixed left **sidebar** (10 sections, inline-SVG icons) + **top bar**
  (global search, live **status pill**, **budget pill**, "Find Me a Sound", settings)
  + **workspace** + optional **right rail** (live status + recently bookmarked).
- **Router**: hash-based `navigate()` + `VIEW_LOADERS` (per-view data loads);
  `data-view` attributes on sidebar + bottom-nav links.
- **10 sections**: Overview · Discovery Search · Sample Pack Intelligence ·
  Weekly Sound Trends · AI Sound Analyzer (graceful "engine not installed" state)
  · My Sound Library (placeholder for next increment) · Favorites · Research
  History · Reports · Settings & Budget (read-only budget + schedule).
- **Overview** now shows 8 KPIs (total / new today / this week / saved packs /
  bookmarked / avg quality / spent / remaining).
- **Responsive**: ≥1440 rail visible; 1024–1439 compact (rail hidden); <1024
  off-canvas sidebar + scrim; <680 top app bar + bottom tab bar + 2-col KPIs.
  Verified **no horizontal overflow** at 1920/1440/1280/1024/768/390/375.
- Tests: **220 pass**. Screenshots captured at 1440, 768, 390.

Files: `app/templates/index.html` (shell + 10 views), `app/static/css/style.css`
(shell styles appended), `app/static/js/app.js` (initShell/navigate/VIEW_LOADERS,
globalSearch, Find modal, loadRail, loadSettings, extra KPIs).

Notes / next: "Find Me a Sound" currently does a keyword search over discoveries
(NL interpretation + ranking is Increment C). AI Sound Analyzer + My Sound
Library are honest placeholders until their engines/scopes are built (C/D).

## Session 2026-12-04 — Increment B (NL discovery search, filters, richer trends)

Scope: frontend + additive backend only. No schema change, no auth/HTTPS/budget
change, no schedule change, no secret touched.

- **NL discovery search (cost-free)**: new `app/search.py` (`interpret()` +
  `rank()`). Deterministic keyword→signal interpretation (genre/category/price/
  keywords) with no LLM call, so it spends **no API budget** and never invents a
  match. New endpoint `GET /api/search/nl` returns `{parsed, findings}`. UI: a
  Describe-a-sound bar on Discovery Search with parsed-signal chips + ranked
  results. Explicitly labelled "interpreted".
- **Discovery filters**: added Genre, Sound type, Creator and Source filters
  (wired through `filterParams()`, `clearFilters()`, `FILTER_LABELS`). Backend
  `query_findings` gained a `source` (source_url LIKE) filter; `/api/findings`
  passes `creator` + `source`. (`genre`/`sound_category` already existed.)
- **Sample pack categories**: added **One-Shots** and **FX** resource types
  (`data/research_topics.json`, `app/research/topics.py`,
  `SOUND_LIBRARY_CATEGORIES`). Genre/Sound-type dropdowns populate from topics.
- **Weekly Sound Trends expanded** into honest subsections: Trending packs,
  New this week, Biggest movers (week-over-week), Genre spotlight, and Newly
  released packs (last 7 days, from our own research). The comparison sections
  say clearly "first snapshot — comparisons start next week" until a second
  snapshot exists (never fabricates movement).
- Fixed a rank bug: the quality bonus must not turn a zero-signal row into a
  result — a row now needs ≥1 real signal (genre/category/keyword/free) to appear.

Files: `app/search.py` (new), `app/main.py`, `app/database.py`,
`app/research/topics.py`, `data/research_topics.json`,
`app/templates/index.html`, `app/static/js/app.js`, `app/static/css/style.css`,
`tests/test_search_nl.py` (new), `tests/test_dashboard_api.py`.

Verified: `node --check` OK; **229 tests pass**; endpoints return real data
(NL "raw gritty analog bass for UKG" → 31 matches; trends rows 15/50); live
HTTPS serves the new bar/trends sections; **no horizontal overflow** at
390/375 (search + trends). Screenshots: Discovery Search 1440, Trends 1440,
Trends 390.

## Session 2026-12-04 — Increment C (analyzer, personal library, overview extras)

Scope: frontend + additive backend (one new table). No change to existing
tables, auth, HTTPS, budget or schedule; no secret touched.

- **AI Sound Analyzer** (`#view-analyzer`) is now live as **attribute-based
  matching** (NOT audio DSP — numpy/librosa/ffmpeg are not installed, so nothing
  is faked). Pick character chips (dark/metallic/distorted/warm/clean/aggressive/
  gritty/wet/raw/analog/sub/growl/wobble/reese) plus genre/sound-type/price →
  `runAnalyze()` calls `/api/search/nl` and filters by genre/type.
- **"Find Me a Sound"** top-bar button now uses the same `/api/search/nl` engine
  and shows the interpreted-signal chips.
- **My Sound Library** (`#view-library`): ADDITIVE table
  `library_items(id, finding_id UNIQUE, status, note, added_at)` (created with
  `CREATE TABLE IF NOT EXISTS`; existing tables untouched). New endpoints
  `GET/POST /api/library`, `PATCH/DELETE /api/library/<finding_id>`. Each finding
  card gained a ＋/▣ "add to library" button; library cards have status
  (want/owned/passed), a note, and Remove. Metadata only — no files uploaded.
- **Overview extras**: "Top creators" (`count_by_creator()`, new `top_creators`
  field on `/api/stats`) + "Recently discovered" (latest 5) under the charts.

Files: `app/database.py`, `app/main.py`, `app/templates/index.html`,
`app/static/js/app.js`, `app/static/css/style.css`,
`tests/test_dashboard_api.py`, `docs/DEVELOPMENT_CHECKLIST.md`.

Verified: `node --check` OK; **233 tests pass**; live DB CRUD checked
(add/list/status-filter/note/remove all returned correct values); live HTTPS
serves the analyzer + library + creators sections; **no horizontal overflow**
at 390 (analyzer, library, analyzer-with-results). Screenshots: Analyzer 1440,
Library 1440 (with item), Overview 1440, Analyzer 390.

NOTE / incident: an early version of `tests/test_library.py` imported `app.main`
without the temp-DB env and inserted ONE stray row (`TestCreator` /
`https://ex/lib-1`) into the real `soundscout.db`. It was deleted (backup taken
first: `backups/soundscout_pre_cleanup_*.db.bak`) and the tests were moved into
`tests/test_dashboard_api.py`, which sets `SOUNDSCOUT_DB` to a temp file before
importing. Real DB is back to the correct finding count; no other stray rows.

## Session 2026-12-04 — Phase 7/8: Plugin Radar + Max for Live Device Radar

Unified radar module. Additive only: no change to existing tables, auth, HTTPS,
budget, or schedules; no new timers; no secret touched.

**Source policy (the important part).** All eight warez/piracy sources named in
the brief (AudioZ, PluginTorrent, Audiotracker, MagesyPro/Tigus, KitsforBeats,
SampleDrive, AMmedial) are **hard-blocked**, together with a few obvious extras
(vsthouse, vsttorrents, vstcrack, keygen, warez, nulled). Policy lives in
`data/radar_sources.json` (`deny_brands` + `priority_domains`) and is enforced by
`app/radar/sources.py::is_denied` at the **fetch layer** — a denied URL is never
fetched, never stored (also re-checked in `db.upsert_radar_item`), and never
rendered or linked. Matching is per hostname label (equal/prefix) so it is
TLD-independent and also catches those domains when SearXNG merely surfaces them.
No scrapers were written for those sites. Discovery uses legitimate sources only
(official developer sites, KVR, Plugin Boutique, Bedroom Producers Blog, Splice,
Isotonik, Gumroad, maxforlive.com, Ableton, Cycling '74, GitHub, …).

**New module `app/radar/`**
- `sources.py` — policy load/validate, `is_denied` / `is_priority` / `is_fetchable`,
  queries + categories per kind.
- `parse.py` — deterministic field extraction (formats, OS, price, discount,
  version, status, category, genres, relevance 0-10). **No LLM, no guessing**:
  anything unsupported stays empty/`unknown`.
- `discover.py` — `RadarDiscovery.run()`: search → deny-gate → optional page fetch
  (bounded, rate-limited) → parse → persist, with injectable searcher/extractor.

**Data model (additive tables):** `radar_items` (one table, `kind` ∈ plugin|m4l,
UNIQUE `dedupe_key` = normalized name|developer, version/status/price/os/formats/
ableton_compat/max_compat/relevance/source_domain/first_seen/updated), `radar_watchlist`,
`radar_developers`. `upsert_radar_item` returns new|update|dupe|blocked and flips
status to `update` when an incoming version differs.

**API (additive):** `GET /api/radar` (filters kind/status/category/genre/os/format/
free/developer/q/watchlist/sort + stats + categories), `GET|POST /api/radar/watchlist`,
`PATCH|DELETE /api/radar/watchlist/<id>`, `GET|POST|DELETE /api/radar/developers`,
`POST /api/radar/scan` (spawns `scripts/radar_scan.py`, flock single-flight).

**Budget:** deterministic parsing means a radar pass costs **₹0** (SearXNG + page
extraction only). Nothing was added to the ₹100 weekly budget.

**Schedules:** unchanged. The radar refresh piggybacks on the existing daily run
and the Sunday 09:00 IST weekly report (`_refresh_radar`), exactly like
`_refresh_trends`. `SOUNDSCOUT_RADAR_DISABLE=1` skips it (pinned in conftest so
tests stay offline).

**Telegram:** daily + weekly digests gained a "Plugin & Max for Live Radar"
section (new plugins, plugin updates, free plugins, new/free M4L devices) with
name, category, free/paid, genre, relevance and the official link. Email still
never used. Bot **commands were deliberately not added** (they need a new inbound
polling process, which would be a new always-on job).

**UI:** one new sidebar entry "Radar" (`#view-radar`, icon `i-radar`) with a
Plugins / Max for Live segmented control, status chips (All/New/Updates/Upcoming/
Discounts/Free/Watchlist), filters (category, genre, OS, format, developer,
search, sort), 8 KPI stats, and cards with NEW/UPDATED/UPCOMING/DISCOUNT/FREE/
PAID/HIGH-RELEVANCE badges, a relevance bar, watchlist star and a Follow-developer
button.

Files: `data/radar_sources.json`, `app/radar/{__init__,sources,parse,discover}.py`,
`app/database.py`, `app/main.py`, `app/templates/index.html`,
`app/static/js/app.js`, `app/static/css/style.css`,
`scripts/radar_scan.py`, `scripts/scheduled_research.py`, `conftest.py`,
`tests/test_radar.py`, `tests/test_dashboard_api.py`.

Verified: **259 tests pass** (offline, ~2s); a real bounded scan captured
**56 items** (35 plugins + 21 M4L) with 0 denied/blocked and real official links
(xferrecords.com, maxforlive.com, cycling74.com …); live HTTPS serves `/api/radar`
and the `#view-radar` markup; watchlist add/filter/stats verified in the browser;
**no horizontal overflow at 390/375** across overview/radar/search/library/trends
(fixed two real bugs found in testing: the mobile `.config-grid` forced a 2-column
layout that overflowed to 526px, and native `<select>`s inside `.config-grid`
weren't dark-themed).

### Phase 7/8 — finish pass (gap check against the brief)

Audited the shipped radar against the brief and closed the remaining gaps:

- **Paid filter** — the radar only had a Free chip. Added a **Paid** chip; Free and
  Paid are now one mutually-exclusive price group (verified: 4 paid, 16 free of 35
  plugins).
- **Release-date filter** — added a **Since** date field (`GET /api/radar?since=YYYY-MM-DD`),
  matched on the real `release_date` when a source provided one, else the discovery
  date (`get_radar_items(..., since=)`).
- **Recently discovered** — added a "Recently discovered (latest 5)" strip on the
  radar view, independent of the active filters.
- **Watchlist alerts** — new `db.radar_watchlist_updates()` returns watched items
  whose status became `update`; surfaced as a "Watchlist updates" digest section
  (the alert channel), so a watched plugin getting a new version is reported.
- **Digest coverage** — `_radar_digest_text` now also emits **Upcoming plugins**,
  **Official plugin discounts** and **Most relevant for bass music**, plus the
  watchlist section, so the daily/weekly Telegram report matches the brief.

Verified: **263 tests pass** (offline ~2s); live `/api/radar` filters confirmed
(paid=4, free=16, since=2026-01-01→56, upcoming=2, discounts=2); no overflow at
390/375/768; exactly **2** soundscout timers (no new jobs); findings still 58;
**0** denied-domain rows in `radar_items`.

### Phase 7/8 — quality pass (name noise + editorial filtering)

The radar's only known rough edge was that some cards showed a page title
("Audio Plugin News 2025") instead of a product name. Fixed deterministically
(no LLM):

- **`clean_name`** now strips search-result noise from titles: a leading date
  ("Mar 9, 2026 · …"), a trailing site/brand segment ("… | KVR Audio",
  "… - Bedroom Producers Blog"), an "… on <domain>" tail and a trailing "...".
- **`detect_article`** flags editorial/roundup/news pages (top-N, "best … 2026",
  "N free …", roundup, news, tutorial, how-to, guide, review, "(2026)"). Flagged
  items score **half** relevance so a real product page outranks an article, and
  they carry an `ARTICLE` badge.
- New `radar_items.article` column (additive ALTER). New **"Products only"** chip
  and `GET /api/radar?articles=0`.
- Existing rows were backfilled: the `article` flag from stored text, and 6 names
  re-derived with a **collision-guarded** update that rewrites `name`+`dedupe_key`
  together (skips if the new key is taken) so dedupe stays sound. DB backed up
  first (`backups/soundscout_pre_radarnames_*.db.bak`).

Result: **37 of 56** items are clean products; "Products only" shows 37 (live),
vs 56 with everything. Verified: **267 tests pass**; live `/api/radar?articles=0`
→ 37; product names now read "Growl", "GRRR", "Beatmaker BERSERK",
"SUBX 808 & Bass", "Bass House & Garage"; budget unchanged (₹3.79, radar = ₹0).

### Production helpers — sound launcher + Get button

- **"Find free & licensed sounds"** card on Discovery Search: a search box plus
  buttons that deep-link **Freesound, Loopmasters, Splice, Looperman** in a new
  tab with the query pre-filled (`SOUND_SITES` / `openSoundSite()` in app.js; the
  query falls back sound-q → nl-q → f-q → global search). All four search URLs
  were verified to return 200. Official catalogues only — no warez, no scraping.
- **"Get ↗" button on every card** (findings, packs, favorites, library, radar):
  a prominent CTA that opens the item's official source page in a new tab, so a
  sound or plugin is one click away while producing. It links to the source of
  truth only — a direct download link to licensed content is never generated.
- Renamed the local-results card "Find sounds" → **"Your discoveries"** so it
  doesn't collide with the new external launcher.
- Audit note: **no view is broken**. Every sidebar view renders; Favorites and My
  Sound Library were merely empty (nothing bookmarked/saved yet) and Settings is
  read-only. There was nothing dead to remove.

Verified: **267 tests pass**; live serves the launcher + Get buttons; no overflow
at 390/375.

## Session 2026-12-04 — GitHub backup + documentation

- **Repo:** `https://github.com/Vineeth-28/SoundScout-AI` — **PRIVATE**, branch
  `master`, initial commit `2370a24`, **104 files**.
- Git initialized (the project was not previously under version control).
- **Docs:** full 18-file set under `docs/` (README + PROJECT_OVERVIEW,
  ARCHITECTURE, TECH_STACK, API_REFERENCE, API_INTEGRATIONS, DASHBOARD_FEATURES,
  RESEARCH_ENGINE, TELEGRAM_BOT, DATABASE, DEPLOYMENT, ENVIRONMENT_VARIABLES,
  SETUP, TESTING, SECURITY, KNOWN_ISSUES, PROJECT_TREE, CHANGELOG), all grounded
  in the actual source.
- **Excluded from the repo:** `.env`, `searxng/.env`,
  `searxng/config/settings.yml` (held a live SearXNG `secret_key` — a sanitised
  `settings.yml.example` was generated instead), `backups/` (contains plaintext
  `.env` copies), `logs/`, `soundscout.db` and its `.bak` files, `.venv/`, and
  generated reports. `.gitignore` was rewritten — the previous version had
  `!soundscout.db`, which would have committed the live database.
- **Secret scan on the staged set: 0 real hits** (verified before commit and
  again against the pushed tree).
- **Note:** the pre-existing `Vineeth-28/soundscout` repository is **PUBLIC** and
  empty. Code was **not** pushed there; the brief required a private repo.

## Session 2026-12-04 — production helpers + data quality

Chosen improvements (1 and 2 from the review).

- **In-app Freesound search.** New `app/freesound.py` (search-only client with a
  TTL cache and licence labelling), `GET /api/freesound`, and
  `scripts/freesound_setup.py` (`status` / `set-key` via hidden `getpass` /
  `test`). The Discovery Search page gained a **Search sounds (in-app)** button
  and result cards with inline audio previews, duration, licence and a link to
  the sound page. Read-only: previews stream from Freesound; nothing is
  downloaded, proxied or stored. With no key the endpoint returns
  `configured: false` and the UI explains how to add one — **no key is required
  for the rest of the app.** `FREESOUND_API_KEY` added to `.env.example`.
- **Deterministic quality re-scoring.** `SoundScoutDB.rescore_quality()` +
  `scripts/rescore_findings.py`. Historical findings had `quality_score = 0`
  (they predate the intelligence fields); they are now scored with the same
  evidence-based function, reading only existing columns — no LLM, no cost, no
  invented metadata. Applied to the live DB: 58 rows changed, average quality
  **0 → 6.93**; the quality chart/histogram and quality sort now populate.
  DB backed up first (`backups/soundscout_pre_rescore_*.db.bak`).
- Docs updated: API_REFERENCE (30 endpoints), ENVIRONMENT_VARIABLES,
  DASHBOARD_FEATURES, TESTING (22 modules / 279 tests), KNOWN_ISSUES (#8 now
  resolved for quality; genre/tags deliberately still empty), PROJECT_TREE,
  CHANGELOG, README.

Verified: **279 tests pass** (offline); live `/api/freesound` degrades cleanly
without a key; quality histogram on the live DB is 4–6:4, 6–8:54.

## Session 2026-12-04 — FINAL: simplification, schedule freeze, production freeze

Goal: turn SoundScout into a lightweight, reliable **sound-discovery hub** and
freeze development.

### Removed
- **AI Sound Analyzer** view — it was attribute/keyword matching, never real audio
  DSP. Gone from the UI and nav.
- **Dashboard views:** Overview (charts/KPIs), old Discovery Search, Sample Pack
  Intelligence, Weekly Sound Trends, My Sound Library, Radar, Research History,
  Reports, Settings & Budget. Nav is now **Sounds + Favorites** only.
- **The whole Freesound API integration:** `app/freesound.py`,
  `scripts/freesound_setup.py`, `tests/test_freesound.py`, `GET /api/freesound`,
  and `FREESOUND_API_KEY` from `.env.example`. No key, OAuth, token or credential
  storage remains.
- The **overnight Telegram messages** (the 00:00 run is now silent).

### Added / changed
- `app/sound_sources.py` — Freesound and Looperman URL builders (query preserved
  and encoded) + the 11 quick-search categories; exposed via
  `GET /api/sound-sites`. Tested by `tests/test_sound_sources.py`.
- New minimal UI: search bar, **Search mine**, **Freesound ↗**, **Looperman ↗**,
  quick-search chips, your discoveries with `Get ↗` and bookmarks, Favorites.
- `scripts/scheduled_research.py` gained `--digest` (and `--daily`); it sends the
  **09:00 IST morning digest** summarising the previous run, and the **weekly
  summary on Sundays** instead. `SoundScoutDB.get_last_run_summary()` feeds it.
- **Schedule finalised (exactly 3 timers):**
  | Unit | Fires (Asia/Kolkata) | Job |
  |---|---|---|
  | `soundscout-research.timer` | Mon,Tue,Wed,Thu,Fri,Sun 00:00 | 15-min research |
  | `soundscout-saturday.timer` | Sat 00:00 | 60-min research (replaces the daily run) |
  | `soundscout-report.timer` | daily 09:00 | morning digest (weekly on Sunday) |
  `soundscout-weekly.{timer,service}` were **removed** so no duplicate report job
  exists. Budget cap unchanged at ₹100/week.
- Fixed a **stuck `research_status`**: a dashboard-triggered session had been left
  in `Running` since 19:11 UTC; it is `Idle` again (no process was alive).

### Verification
- **284 tests pass** (offline, ~2s), 22 modules.
- `systemd-analyze calendar` validated all three OnCalendar expressions.
- Live: `/api/sound-sites` returns both sites + 11 categories and preserves the
  query; UI shows exactly 2 nav items and 2 views; 58 discoveries render with
  working `Get ↗` links.
- Services: dashboard + Caddy active; DB intact (58 findings, 120 radar items).
- One-off run scheduled for 02:30 IST today via a **transient** systemd unit (no
  permanent schedule added).

Development is now **frozen** per the owner's instruction.
