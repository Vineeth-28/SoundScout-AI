# Database

**Type:** SQLite, single file (`soundscout.db` by default; `SOUNDSCOUT_DB`
overrides it). Accessed through the stdlib `sqlite3` module only — no ORM, no
migration framework.

**Access layer:** `app/database.py` → `SoundScoutDB`. A new connection is opened
per operation (`timeout=30`, `row_factory = sqlite3.Row`). Schema creation and
additive migrations run in `_create_tables()` on construction.

## Tables

### `findings` — the discovery catalogue
| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER PK | |
| `source_url` | TEXT | part of `UNIQUE(source_url, title)` |
| `title` | TEXT | part of the unique key |
| `description` | TEXT | |
| `price` | TEXT | as stated by the source |
| `free_status` | TEXT | `free` / `paid` / `unknown` |
| `date_discovered` | TEXT | UTC `YYYY-MM-DD HH:MM:SS` |
| `relevance_score` | REAL | composite discovery score |
| `category` | TEXT | genre **or** resource type |
| `filename` | TEXT | |
| `verified` | INTEGER | 0/1 (additive migration) |
| `bookmarked` | INTEGER | 0/1 (additive migration) |
| `genre` | TEXT | music-intelligence genre (Priority 5, additive) |
| `sound_category` | TEXT | additive |
| `tags` | TEXT | comma-separated, vocabulary-filtered |
| `producer` | TEXT | |
| `formats` | TEXT | |
| `sample_count` | INTEGER | |
| `license` | TEXT | |
| `commercial_use` | TEXT | default `unknown` |
| `royalty_free` | TEXT | default `unknown` |
| `quality_score` | REAL | evidence-based, computed locally |

### `research_runs` — per-round history
`id, run_id, round_number, total_rounds, topic, category, status, trigger,
started_at, finished_at, queries, sources_discovered, sources_fetched,
findings_accepted, findings_rejected, findings_duplicate, errors, message`
Indexes: `idx_runs_run_id`, `idx_runs_started`.

### `research_status` — single-row live state
`id (always 1), state, run_id, trigger, round_number, total_rounds,
current_topic, current_category, phase, progress, detail, last_error, started_at,
updated_at, last_success_at, last_run_finished_at, last_run_state, next_run_at,
stop_requested, rounds_limit, duration_limit`

`stop_requested`, `rounds_limit`, `duration_limit` were added as additive columns.
`next_run_at` is always NULL — there is no self-scheduling.

### `search_history`
`id, query, category, results_count, date_searched`.

### `categories`
`id, name, description`.

### `trend_snapshots` — Splice chart captures
`id, source, chart, snapshot_date, rank, name, creator, samples, presets,
direction, delta, score, url, captured_at`
`UNIQUE(source, chart, snapshot_date, rank)`, index `idx_trends_key`.

### `library_items` — personal sound library (additive)
`id, finding_id (UNIQUE), status, note, added_at`.
`status` ∈ `want` / `owned` / `passed`.

### `radar_items` — plugins + Max for Live (additive)
`id, kind, dedupe_key (UNIQUE), name, developer, category, version,
release_date, status, os, formats, free_status, price, discount, description,
genre, genres, relevance_score, official_url, release_url, purchase_url,
source_domain, ableton_compat, max_compat, verified, first_seen_at, updated_at,
discovered_at, article`
Index `idx_radar_kind`. `kind` ∈ `plugin` / `m4l`; `article` (additive) flags
editorial/roundup pages.

### `radar_watchlist` / `radar_developers` (additive)
`id, item_id (UNIQUE), note, added_at` and `id, developer (UNIQUE), added_at`.

## Relationships

```mermaid
erDiagram
    findings ||--o| library_items : "finding_id"
    radar_items ||--o| radar_watchlist : "item_id"
    research_runs }o--|| research_status : "run_id (latest)"
    trend_snapshots }o--|| trend_snapshots : "previous snapshot date"
```

No foreign keys are declared (SQLite defaults to off); relationships are
enforced in application code. `library_items.finding_id` and
`radar_watchlist.item_id` are UNIQUE so an item can only be saved once.

## Indexes

| Index | Table | Columns |
|---|---|---|
| `idx_runs_run_id` | research_runs | run_id |
| `idx_runs_started` | research_runs | started_at |
| `idx_trends_key` | trend_snapshots | source, chart, snapshot_date |
| `idx_radar_kind` | radar_items | kind, status |
| *(implicit)* | findings | UNIQUE(source_url, title) |
| *(implicit)* | library_items / radar_watchlist / radar_developers / radar_items | UNIQUE constraints |

## Data lifecycle

- **Insertion:** research sessions insert findings; radar scans upsert radar
  items; Splice captures insert trend snapshots (idempotent by unique key).
- **Update:** `radar_items` upsert returns `new` / `update` / `dupe` / `blocked`
  and only rewrites rows when a tracked field changed.
- **Deletion:** findings are **never deleted** by the application. Duplicates are
  simply not re-inserted. Radar items can be removed implicitly only via the
  watchlist (which removes a watch entry, not the item).
- **Reset:** the weekly budget store resets per IST ISO week; no table is cleared.
- **Backups:** the owner takes manual `.bak` copies before risky changes; these
  are git-ignored.

## Not verified

- Row counts change at runtime (a scheduled run may add findings/radar items).
  Counts quoted in this documentation set were taken at documentation time and
  will drift.
- No explicit `PRAGMA journal_mode` is set in code; the effective journal mode is
  therefore SQLite's default for the file (`Not verified` whether WAL is enabled
  on the host).