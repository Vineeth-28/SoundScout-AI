# Changelog

History reconstructed from `docs/DEVELOPMENT_CHECKLIST.md`, source code and
recorded build sessions. **Only changes supported by those records are listed.**
Dates are as recorded in the project's own log (2026-12-03 / 2026-12-04,
UTC/IST as noted). Nothing here is invented.

The authoritative, detailed log is
[DEVELOPMENT_CHECKLIST.md](DEVELOPMENT_CHECKLIST.md).

---

## 2026-12-03

- **Project foundation.** Flask dashboard, SQLite `SoundScoutDB`, OpenRouter
  client, SearXNG-based web search, page extraction, first report generator,
  legacy overnight workflow scripts.
- **Priority 1 — security hardening.** Loopback-only bind, HTTP Basic auth,
  login rate limiting, security event log with secret sanitisation.
- **Priority 2 — controlled research.** Removed the automatic nightly cron;
  research now starts only on explicit action. Added the bounded session runner
  with flock single-flight and a DB-flag stop mechanism.
- **Priority 3 — dashboard basics.** Premium dark design system, tabbed layout,
  bookmarks (additive column), sort/filter options, `/api/sessions`.
- **Priority 4 — scheduled reports.** Daily + weekly report generation, Telegram
  notification path, digest content, schedule wiring.
- **Priority 5 — music intelligence.** Fixed vocabulary normalisation
  (`intelligence.py`), additive finding columns (genre/sound_category/tags/
  producer/formats/sample_count/license/commercial_use/royalty_free/
  quality_score), evidence-based quality scoring, tag/genre filters.
- **Priority 6 — sample packs & Splice trends.** Splice chart fetch/parse,
  `trend_snapshots` table, `/api/trends` and `/api/samplepacks`, trends digest.

## 2026-12-04

- **Budget optimization & schedule verification.** `app/research/budget.py`
  introduced with a hard ₹100/week cap, per-call token accounting and IST-week
  bucketing. Schedule split: weekday 15 min / 3 rounds, Saturday 60 min /
  6 rounds (replacing the weekday session). Weekly report timer at Sunday
  09:00 IST. Reports made Telegram-only. `SOUNDSCOUT_REPORTS_DIR` added so tests
  cannot overwrite real reports.
- **Premium dashboard redesign (Phase 4).** Rebuilt the UI into a dark SaaS
  interface with charts, KPIs and genre colouring.
- **Increment A — application shell.** Replaced the tabbed layout with a sidebar
  shell: 10 sections, top bar (global search, status/budget pills, "Find Me a
  Sound"), optional right rail, hash router with per-view loaders, responsive
  breakpoints down to 375px.
- **Increment B — NL search, filters, richer trends.** Added the deterministic
  natural-language search (`app/search.py`, `/api/search/nl`) at zero API cost,
  extra discovery filters (genre, sound type, creator, source), the One-Shots and
  FX resource types, and expanded Weekly Trends (new this week, biggest movers,
  genre spotlight, newly released packs).
- **Increment C — analyzer, library, overview extras.** Attribute-based AI Sound
  Analyzer (no DSP), "Find Me a Sound" switched to the NL engine, the additive
  `library_items` table with status/note and `/api/library`, and Overview
  additions (top creators, recently discovered).
- **Phase 7/8 — Plugin Radar + Max for Live Radar.** New `app/radar/` package
  (policy, deterministic parsing, discovery), additive `radar_items`,
  `radar_watchlist`, `radar_developers` tables, radar API endpoints, `radar_scan.py`,
  a Radar dashboard view, and radar sections in the daily/weekly Telegram digests.
  **Piracy/warez sources are hard-blocked at the fetch layer** and no scrapers
  were written for them. Radar parsing is deterministic, so radar scans add ₹0 to
  the API budget and introduce no new schedules.
- **Phase 7/8 finish pass.** Added the Paid filter, a release-date ("Since")
  filter, a Recently-discovered strip, watchlist update alerts, and the missing
  digest sections (upcoming, discounts, bass-music relevance, watchlist updates).
- **Phase 7/8 quality pass.** `clean_name()` strips search-result noise from
  titles; `detect_article()` flags editorial/roundup pages (halved relevance,
  filterable via "Products only", `ARTICLE` badge); additive `article` column;
  existing rows back-filled with a collision-guarded key rewrite.
- **Production helpers.** "Find free & licensed sounds" launcher (Freesound,
  Loopmasters, Splice, Looperman — deep links, new tab) and a "Get ↗" official
  source button on every card.

## Unreleased / current state

### Final simplification (production freeze)
- **Dashboard reduced to two views:** Sounds (search + Freesound/Looperman launchers
  + quick-search chips + your discoveries) and Favorites. Removed: Overview charts,
  old Discovery Search, Sample Pack Intelligence, Weekly Sound Trends, AI Sound
  Analyzer, My Sound Library, Radar, Research History, Reports, Settings.
- **Freesound API integration removed entirely** — no key, no OAuth, no token
  storage. `app/freesound.py`, `scripts/freesound_setup.py` and their tests were
  deleted; `FREESOUND_API_KEY` is gone from `.env.example`. Freesound and
  Looperman are now **external search links** (`app/sound_sources.py`,
  `GET /api/sound-sites`) that open the site in a new tab with the query preserved.
  No scraping, no download automation.
- **Schedule finalised:** research runs 00:00 IST daily **except Saturday**;
  Saturday has its own 00:00 IST 1-hour session that replaces the daily run; a
  **silent** night run (no Telegram at night); one **09:00 IST** morning digest
  that summarises the previous run, replaced by a weekly summary on Sundays. The
  old `soundscout-weekly.*` units were removed so there is exactly one report job.
- New `--digest` (and `--daily`) mode in `scripts/scheduled_research.py`;
  `SoundScoutDB.get_last_run_summary()` feeds the digest.

### Status
- Test suite: **284 passing**, 22 modules, fully offline.
- Three soundscout timers: research (Mon-Fri+Sun 00:00 IST), saturday (Sat 00:00 IST),
  report (09:00 IST daily). No others.
- Open items are listed in [KNOWN_ISSUES.md](KNOWN_ISSUES.md).

## Not recorded

No dated history exists before 2026-12-03 in the project's own records, and the
project was not under version control during that period — so earlier
development is **not** reconstructed here.