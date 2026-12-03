# Project Overview

## Purpose

SoundScout AI is a **private, self-hosted research agent for bass-music
production**. It automates the tedious part of sample/plugin hunting — trawling
release pages, marketplaces and developer sites — and turns the results into a
verified, scored, de-duplicated catalogue you can browse on a dashboard and
receive by Telegram.

Primary genres: **UK Garage, UK Bass, Dubstep, Riddim, Trap, Baile Funk.**
Sound-design focus: gritty analog bass, growls, wobbles, reese/sub bass, wet and
unprocessed samples, and the packs/presets/plugins that produce them.

Core design rules the codebase actually enforces:

1. **No invented data.** Anything a source does not state (price, licence,
   compatibility, release date, popularity) is stored as empty/`unknown`.
2. **No piracy.** Piracy/warez domains are hard-blocked at the fetch layer and
   never fetched, stored, rendered or linked.
3. **Hard spend limit.** A ₹100/week API budget guard stops research when hit.
4. **No silent automation.** Nightly research was deliberately removed; scheduled
   runs use systemd timers the owner enabled, and each run is bounded.

## Feature inventory & status

Legend: **Implemented** = in code and exercised by tests/verification ·
**Partial** = works but limited · **Unverified** = believed present, not
independently confirmed in this audit.

### Research & discovery
| Feature | Status | Where |
|---|---|---|
| Bounded multi-round research sessions | Implemented | `app/research/session.py`, `scripts/research_session.py` |
| Configurable genre × resource-type strategy | Implemented | `app/research/topics.py`, `data/research_topics.json` |
| URL validity/reachability verification | Implemented | `app/research/verification.py` |
| Composite relevance scoring | Implemented | `app/research/scoring.py` |
| De-duplication (normalised URL + title + domain) | Implemented | `app/research/dedupe.py` |
| Music-intelligence normalisation (fixed vocabularies) | Implemented | `app/research/intelligence.py` |
| LLM classification via OpenRouter | Implemented | `app/ai/research_pipeline.py`, `app/ai/openrouter_client.py` |
| Local SearXNG search + DuckDuckGo fallback | Implemented | `app/websearch/` |
| Page text extraction | Implemented | `app/websearch/extract.py` |
| Weekly ₹100 budget guard | Implemented | `app/research/budget.py` |
| Single-flight locking | Implemented | `flock` on `logs/overnight.lock` |

### Radar (Phase 7/8)
| Feature | Status | Where |
|---|---|---|
| Plugin discovery (new/update/upcoming/discount) | Implemented | `app/radar/discover.py` |
| Max for Live device discovery | Implemented | `app/radar/discover.py` |
| Warez/piracy denylist enforced at fetch | Implemented | `app/radar/sources.py`, `data/radar_sources.json` |
| Deterministic field parsing (no LLM, no cost) | Implemented | `app/radar/parse.py` |
| Editorial/roundup flagging + `ARTICLE` badge | Implemented | `app/radar/parse.py` |
| Watchlist + followed developers + update alerts | Implemented | `app/database.py`, digest |

### Dashboard
| Feature | Status | Where |
|---|---|---|
| Sidebar shell, 11 views, hash router | Implemented | `app/templates/index.html`, `app/static/js/app.js` |
| Live research progress + start/stop | Implemented | `/api/status`, `/api/run`, `/api/stop` |
| KPIs, genre/quality/activity charts | Implemented | `app/static/js/app.js` |
| Filters + search + bookmarks | Implemented | `/api/findings`, `/api/bookmark` |
| Natural-language search (deterministic, cost-free) | Implemented | `app/search.py`, `/api/search/nl` |
| Personal sound library (status + notes) | Implemented | `library_items`, `/api/library` |
| Plugin / M4L radar UI | Implemented | `#view-radar` |
| Sound launcher (Freesound/Loopmasters/Splice/Looperman) | Implemented | `SOUND_SITES` in `app.js` |
| "Get ↗" official-source button on cards | Implemented | `findingCard` / `radarCard` |
| AI Sound Analyzer | **Partial** | Attribute/keyword matching only — no audio DSP (no numpy/librosa/ffmpeg installed) |
| Weekly Sound Trends | **Partial** | Needs ≥2 Splice snapshots before movement comparisons populate |

### Reporting & ops
| Feature | Status | Where |
|---|---|---|
| Daily + weekly Telegram digests | Implemented | `scripts/scheduled_research.py`, `app/notify.py` |
| Telegram bot commands (`/plugins`, `/m4l`, …) | **Not implemented** | Deliberately omitted — needs an inbound polling process |
| Email notifications | Implemented but unused for reports | `app/notify.py` (reports are Telegram-only) |
| Daily report files (MD + HTML) | Implemented | `app/reports.py` → `reports/` |
| systemd timers (daily research, weekly report) | Implemented | `deploy/*.timer` |
| Login rate limiting + security log | Implemented | `app/security.py` |
| Tailscale-only dashboard access | **Not implemented** | Requires owner's PC enrolled in Tailscale |

## Goals

- Keep the owner's weekly API spend under ₹100 with zero manual accounting.
- Surface **high-quality, relevant** discoveries rather than volume.
- Stay fully self-hosted and private: no third-party SaaS beyond the LLM/search
  calls, and no data leaving the VPS except via the owner's own Telegram bot.
- Never present unverified information as fact.

## Non-goals

- Redistributing or providing download links to licensed/copyrighted material.
- Cracked/pirated plugin discovery of any kind.
- Multi-user SaaS operation (single owner, HTTP Basic auth).
