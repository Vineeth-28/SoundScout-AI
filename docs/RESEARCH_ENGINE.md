# Research Engine

Source of truth: `app/research/` plus the CLI wrappers in `scripts/`.

## Components

| Module | Responsibility |
|---|---|
| `app/research/topics.py` | Topic strategy — genres × resource types from `data/research_topics.json` (`SOUNDSCOUT_TOPICS_FILE` override) |
| `app/research/session.py` | `ResearchSession` — the bounded multi-round loop, progress + stop handling |
| `app/research/verification.py` | URL validity, normalisation, domain extraction, reachability |
| `app/research/scoring.py` | Composite relevance: resource relevance + freshness + date parsing |
| `app/research/dedupe.py` | De-duplication by normalised URL, normalised title, and (domain, title) |
| `app/research/intelligence.py` | Fixed vocabularies (GENRES, SOUND_CATEGORIES, SOUND_TAGS) + normalisers + evidence-based `quality_score()` |
| `app/research/budget.py` | `WeeklyBudget` — hard ₹100/week guard |
| `app/research/errors.py` | Typed errors |
| `app/ai/research_pipeline.py` | Category-aware pipeline: verify → dedupe → extract → LLM classify → persist |
| `app/research_runner.py` | Legacy workflow runner + `flock` lock helper |

## Workflow

```mermaid
flowchart TB
    S[Select topics:<br/>genres × resource types] --> Q[Build query]
    Q --> SR[SearXNG search]
    SR --> V[Validate + verify URLs]
    V --> DD{Dedupe vs DB}
    DD -->|dup| SKIP[skip, count duplicate]
    DD -->|new| EX[Extract page text]
    EX --> LLM[LLM classify + score]
    LLM --> NM[Normalise to vocabulary]
    NM --> QS[Compute quality score from evidence]
    QS --> INS[Insert finding]
    INS --> PR[Update progress/status]
    PR --> R{Rounds left AND<br/>time left AND<br/>budget left?}
    R -->|yes| Q
    R -->|no| DONE[Mark Completed]
```

Each round is recorded in `research_runs`; live state lives in the single-row
`research_status` table, which the dashboard polls.

## Topics

`data/research_topics.json` defines:

- `defaults` — rounds, duration, max results/pages/findings, default genres.
- `genres` — UK Garage, UK Bass, Dubstep, Riddim, Trap, Baile Funk, each with a
  query fragment and keyword list.
- `resource_types` — Sample Packs, Raw Audio Samples, One-Shots, FX, Analog Bass
  Samples, Gritty Bass Samples, Growl Bass, Wobble Bass, Sub & Reese Bass, Drum
  Loops & Percussion, Wet / Unprocessed Sounds, Serum Presets, Synth Presets,
  Plugins, Sound Design Tutorials, Producer Resources.

Editing this file changes research targets **without touching code**.

## Discovery logic

Search results are filtered and scored before storage:

1. **Validity** — malformed URLs dropped.
2. **Reachability** — checked via `verification.check_reachable` where used.
3. **Relevance** — `resource_relevance(text, keywords)` plus a freshness factor
   from any publication date, combined into `rank_score` and stored in the
   finding's `relevance_score`.
4. **Quality** — an evidence-based `quality_score` computed locally from what the
   source actually provided (never model-fabricated).

## Ranking & filtering

- The dashboard supports sorting by newest / score / price / quality and filters
  by category, genre, sound type, creator, source, tag, price, relevance floor,
  verified and bookmarked.
- `/api/search/nl` adds deterministic keyword→signal interpretation with a
  **signal gate**: a row must match at least one real signal (genre, category,
  keyword or the free flag) to be returned; the quality bonus only *orders*
  matches and can never promote a zero-signal row.

## Deduplication

- Primary key: normalised source URL.
- Secondary guards: normalised title, and the `(domain, title)` pair.
- Nothing is ever deleted — duplicates are simply not re-inserted and the caller
  records a duplicate count.
- The `findings` table additionally has `UNIQUE(source_url, title)` at the DB level.

## Scheduling

| Timer | Fires | Runs |
|---|---|---|
| `soundscout-research.timer` | `00:00 IST` daily (Persistent=true) | `scheduled_research.py` → weekday plan **15 min / 3 rounds**; **Saturday 60 min / 6 rounds** (replaces the weekday session — never both) |
| `soundscout-weekly.timer` | `Sun 09:00 IST` | `scheduled_research.py --weekly` — weekly report + digest, **no research** |

`_scheduled_plan()` in `scripts/scheduled_research.py` chooses the plan by
weekday; explicit `--rounds` / `--duration-minutes` override it. The timer is
enabled by the owner; the engine itself does not self-schedule.

Radar discovery piggybacks on these same runs (`_refresh_radar`) — it introduces
**no new timers**.

## Budget handling

```mermaid
flowchart LR
    A[Before each LLM call] --> B{WeeklyBudget.exhausted?}
    B -->|yes| C[BudgetExceededError<br/>session stops]
    B -->|no| D[Call OpenRouter]
    D --> E[Add usage tokens × pricing]
    E --> F[Persist data/budget.json]
```

- Store: `data/budget.json`, bucketed by IST ISO week (`week_key`), auto-resetting.
- Hard cap: `SOUNDSCOUT_WEEKLY_BUDGET_INR` (default **100**) with
  `SOUNDSCOUT_USD_INR` (default 93.08).
- Enforced in `OpenRouterClient.guard`, re-raised by the pipeline, and the session
  records `budget_exhausted`.
- The scheduler also does a **pre-flight skip**: if the budget is already spent it
  skips the session entirely and notifies.

**Measured, not assumed:** one 15-minute weekday run used 50 calls ≈ $0.0244 ≈
₹2.28; a full week is ≈ **₹18–20**, comfortably under the ₹100 cap. The radar
adds ₹0 because it makes no LLM calls.

## Stop semantics

Stop is a **database flag**, not a signal: `SoundScoutDB.request_stop()` sets
`stop_requested=1`; the session polls it between page fetches (via a stop-aware
extractor) and between rounds, then marks the run `Stopped`. A new session clears
the flag at start.

## Single-flight

An exclusive `flock` on `logs/overnight.lock` (shared by the legacy workflow and
the session runner, and by the radar on `logs/radar.lock`) guarantees only one
run of a given kind at a time. The exit code `3` means "locked".