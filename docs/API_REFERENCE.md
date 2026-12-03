# API Reference

All endpoints are defined in **`app/main.py`** (Flask). Every endpoint except
`/health` and the static shell requires **HTTP Basic authentication**
(`DASHBOARD_USER` / `DASHBOARD_PASSWORD` from `.env`), enforced by the
`@requires_auth` decorator, which also applies per-IP login rate limiting
(`app/security.py`).

Conventions:
- JSON in, JSON out.
- Auth failure → `401`. Rate-limited auth failure → `429` + `Retry-After`.
- Unknown/invalid parameters generally fall back to a default rather than erroring.
- Responses are plain `flask.jsonify` output; note that Flask sorts JSON keys.

---

## Core / status

### `GET /`
Serves the dashboard single-page shell (`app/templates/index.html`).
**Auth:** required. **Response:** HTML.

### `GET /api/status`
Current research state and headline totals. Polled by the dashboard.
**Params:** none.
**Response:**
```json
{"state": "Idle|Running|Completed|Failed|Stopped",
 "run_id": "...", "phase": "...", "progress": "...",
 "round": 0, "total_rounds": 0, "category": "...",
 "discovered": 0, "saved": 0, "errors": 0, "duplicates": 0,
 "searches": 0, "sources": 0, "rejected": 0,
 "started_at": "...", "elapsed": "...", "detail": "...",
 "totals": {"findings": 0, "new_today": 0, "bookmarked": 0}}
```

### `GET /health`
Liveness probe. **Auth:** not required. **Response:** `200` plain OK payload.

---

## Findings & search

### `GET /api/findings`
Query the discovery catalogue.
**Params (all optional):** `category`, `topic`, `date`, `q`, `free_status`,
`min_score`, `max_price`, `min_quality`, `verified` (0/1), `bookmarked` (0/1),
`tag`, `genre`, `sound_category`, `creator`, `source`, `sort`
(`newest|score|price|quality`), `limit` (default 200), `newest` (truthy).
**Response:** `{"findings": [...], "count": N}`.

### `GET /api/search/nl`
Deterministic natural-language discovery search (no LLM, no API cost). Parses the
query into genre/category/price/keyword signals and ranks findings with `rank()`.
**Params:** `q` (free text), `limit` (default 30).
**Response:** `{"query": "...", "parsed": {"genres": [], "categories": [],
"free": false, "keywords": []}, "findings": [...], "count": N}`.
**Source:** `app/search.py`. **Errors:** `500` if the search module fails to import.

### `GET /`, `/search`, `/findings`, `/categories`, `/findings/count-by-category`
Legacy/backwards-compatible read endpoints kept for the old UI and scripts.
**Auth:** required.

### `POST /add-finding`
Legacy write endpoint for inserting a finding. **Auth:** required.

---

## Dashboard aggregates

### `GET /api/categories`
Categories table plus per-category counts, and the topic strategy
(genres / resource types) used to populate filter dropdowns.
**Response:** `{"categories": [...], "counts": [...], "genres": [...], "resource_types": [...]}`.

### `GET /api/stats`
Read-only aggregates for the Overview charts.
**Response:**
```json
{"genres": [{"genre": "...", "count": 0}],
 "categories": [...], "quality": [{"lo":0,"hi":2,"count":0}],
 "activity": [{"day":"2026-12-04","accepted":0,"rounds":0}],
 "weekly_spend": {...}, "top_creators": [{"creator":"...","count":0}]}
```

### `GET /api/samplepacks`
Sample-pack intelligence: findings restricted to pack/preset/plugin categories
(or rows carrying `sample_count`).
**Params:** same filter family as `/api/findings`, plus `pack_type`.
**Response:** `{"findings": [...], "count": N}`.

### `GET /api/trends`
Splice chart snapshots + keyword spotlight.
**Response:** `{"charts": {"packs": {"available": bool, "snapshot_date": "...",
"has_previous": bool, "rows": [...]}}, "spotlight": {"<genre>": [...]}}`.
**Honesty note:** with no snapshot the response says so; movement is only
reported when a previous snapshot exists. See `app/trends/splice.py`.

### `GET /api/sessions`
Research history grouped by `run_id`. **Params:** `limit` (default 50).

### `GET /api/runs`
Recent per-round runs plus daily history.
**Response:** `{"runs": [...], "history": [...]}`.

### `GET /api/topics`
The configurable topic strategy (genres, resource types, session defaults).

### `GET /api/reports`
Lists generated report files. **Response:** `{"reports": [{"name","url","kind","size","modified"}]}`.

### `GET /reports/<path:filename>`
Serves a generated report file from `reports/`. **Auth:** required.

---

## Bookmarks

### `GET /api/freesound`
In-app Freesound search (free / CC-licensed sounds). Read-only: links Freesound's
own preview MP3s and sound pages; nothing is downloaded, proxied or stored.
**Params:** `q` (search text), `limit` (default 12, capped 50).
**Response (configured):** `{"configured": true, "query": "...", "results": [
{"id","name","username","duration","license","license_url","preview","page","tags"}],
"count": N}`.
**Response (no key):** `{"configured": false, "results": [], "count": 0, "message": "..."}`
— no error, so the UI degrades cleanly.
**Errors:** `502` when Freesound rejects the key (401), rate-limits (429) or
fails. **Source:** `app/freesound.py`.

### `POST /api/bookmark`
Toggle or set a finding's bookmark flag.
**Body:** `{"id": N}` or `{"id": N, "bookmarked": true|false}`.
**Response:** `{"success": true, "id": N, "bookmarked": bool, "bookmarked_total": N}`.
**Errors:** `400` invalid id, `404` finding not found.

---

## Personal sound library

Metadata-only library (status + note per finding). Backed by the additive
`library_items` table.

### `GET /api/library`
**Params:** `status` (`want|owned|passed`).
**Response:** `{"items": [...], "count": N, "ids": [N, ...]}`. Items are findings
joined with `library_status`, `note`, `library_added_at`.

### `POST /api/library`
**Body:** `{"finding_id": N, "status": "want|owned|passed", "note": "..."}`.
Upsert by finding. **Response:** `{"success": true, "finding_id": N, "ids": [...]}`.
**Errors:** `400` invalid id.

### `PATCH /api/library/<finding_id>`
**Body:** `{"status": "...", "note": "..."}` (either/both).

### `DELETE /api/library/<finding_id>`
Removes the item from the library. **Response:** `{"success": true, "id": N, "ids": [...]}`.

---

## Radar (plugins + Max for Live)

All radar endpoints are additive and backed by `radar_items`,
`radar_watchlist`, `radar_developers`.

### `GET /api/radar`
**Params:** `kind` (`plugin|m4l`), `status` (`new|update|upcoming|discount`),
`category`, `genre`, `os`, `format`, `free` (`free|paid`), `developer`, `q`,
`since` (YYYY-MM-DD; matches `release_date`, else discovery date), `articles`
(`0` = exclude editorial/roundup pages), `watchlist` (`1`), `sort`
(`relevance|newest|release|name`), `limit` (default 300).
**Response:**
```json
{"items": [...], "count": N,
 "stats": {"total":0,"by_kind":{},"by_status":{},"free":0,"watched":0,"developers_followed":0},
 "categories": [...], "watched_ids": [N], "scanning": false}
```

### `GET /api/radar/watchlist`
**Response:** `{"items": [...], "watched_ids": [...], "developers": [...], "stats": {...}}`.

### `POST /api/radar/watchlist`
**Body:** `{"id": N}` to watch, `{"id": N, "remove": true}` to unwatch.
**Response:** `{"success": true, "id": N, "watched_ids": [...], "stats": {...}}`.
**Errors:** `400` invalid id.

### `PATCH /api/radar/watchlist/<item_id>`
**Body:** `{"note": "..."}`.

### `DELETE /api/radar/watchlist/<item_id>`

### `GET /api/radar/developers`
**Response:** `{"developers": [{"developer": "...", "added_at": "..."}]}`.

### `POST /api/radar/developers` / `DELETE /api/radar/developers`
**Body:** `{"developer": "Name"}`. **Errors:** `400` if missing.

### `POST /api/radar/scan`
Launches one bounded radar scan as a detached subprocess
(`scripts/radar_scan.py`, flock-guarded).
**Body:** `{"kind": "plugin|m4l|all"}` (default `all`).
**Response:** `{"success": true, "pid": N, "kind": "all", "message": "..."}` with `202`.
**Errors:** `400` bad kind, `409` a scan is already running.

---

## Research control

### `POST /api/run`
Starts exactly one bounded research session (spawns `scripts/research_session.py`).
**Body / params:** `rounds`, `duration_minutes` or `duration_s`, `max_results`,
`max_pages`, `max_findings`, `categories` (comma-separated or list).
**Response:** `202` with `{"success": true, "pid": N, "rounds": N,
"duration_seconds": N, "categories": [...]}`.
**Errors:** `400` invalid parameters / unknown category / `rounds <= 0`,
`409` a session is already running, `500` spawn failure.

### `POST /api/stop`
Requests a cooperative stop of the running session (sets
`research_status.stop_requested`; the session stops between page fetches).
**Response:** `202`. **Errors:** `409` if nothing is running.

---

## Notes

- **Endpoint count:** 30 routes, verified by `grep -c '@app.route' app/main.py`.
- Legacy endpoints (`/search`, `/findings`, `/add-finding`, …) exist for
  backwards compatibility and are marked as such in code.
- No endpoint fabricates data: aggregates over empty tables return zeroes, and
  chart/trend endpoints describe their empty state instead of inventing one.
