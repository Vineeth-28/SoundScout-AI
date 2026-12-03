# Known Issues & Technical Debt

Honest inventory. Nothing here is hidden in the code.

## Functional gaps

### 1. Telegram bot commands are not implemented
The brief listed `/plugins`, `/pluginupdates`, `/freeplugins`, `/m4l`,
`/freem4l`, `/watchlist`, `/radar`, `/budget`. The bot is **outbound-only**
(no `getUpdates` loop, no webhook), so it cannot receive commands.
Implementing them requires a new always-on polling service, which conflicts with
the "no additional scheduled jobs" constraint. The same information ships in the
scheduled digests.

### 2. Weekly Sound Trends cannot show movement yet
Movement panels ("Biggest movers") need **two** Splice snapshots. With only one
captured, the UI correctly says "comparisons start next week". This resolves
itself after the next weekly run.

### 3. Tailscale-only dashboard access
Not implemented. The tailnet currently contains only the server and the owner's
iPhone; the owner's PC is not enrolled. Enabling a Tailscale-only ACL before the
PC is verified would lock the owner out.

## Data-quality issues

### 4. Radar names are heuristic
`clean_name()` strips date prefixes, site suffixes and "on <domain>" tails, but
some entries are still page titles rather than product names (e.g. a news
headline). Editorial pages are flagged `ARTICLE` and can be filtered with
"Products only", but the heuristic can misclassify.
**Improving this properly likely needs targeted per-source extraction rules.**

### 5. Radar coverage is query-driven, not source-driven
Discovery is SearXNG queries against the wide web plus a priority-domain ranking
hint. There is no per-developer crawl, so a quiet developer may not be picked up
promptly.

### 6. `release_url` / `purchase_url` are unused
The columns exist for "official release page" and "authorised purchase link" but
nothing populates them; cards use `official_url` for both. Populating them
reliably would require per-store parsing.

### 7. Old findings predate music-intelligence scoring
Rows inserted before the Priority-5 fields existed have empty `genre`,
`sound_category` and `tags`. Their **`quality_score` has since been re-computed**
deterministically from the stored evidence (`scripts/rescore_findings.py`), so
the quality chart and quality sort now work across the whole catalogue. Genre
and tags remain empty on those rows deliberately — deriving them would mean
inventing metadata the source never stated.

## Technical debt

### 8. Duplicate dashboard concepts
"Favorites" (bookmarked findings) and "My Sound Library" (saved with status+note)
overlap. They are distinct now, but a user may see them as redundant.

### 9. Legacy endpoints and scripts still present
`/search`, `/findings`, `/add-finding`, plus `scripts/overnight_workflow.py`,
`scripts/live_research.py`, `scripts/overnight_scheduler.py` are legacy paths
kept for compatibility. They are not on the current execution path.

### 10. No dependency lockfile
`requirements.txt` uses range pins. Installs are not byte-reproducible and no
automated vulnerability audit is configured.

### 11. `datetime.utcnow()` is deprecated
Used in `app/database.py` and `app/reports.py`. Python 3.12 warns on every call
(437 warnings in the suite). Harmless today; will break on a future Python.

### 12. `app/scrapers/base.py` is a stub
The `scrapers/` directory is empty apart from a base class; no concrete scraper
exists. Real discovery goes through `app/websearch/` instead.

### 13. Single-writer SQLite
Fine for one owner. Concurrent heavy writes (e.g. two radar scans) are prevented
by flock rather than by database concurrency.

## Operational risks

### 14. Backups may contain plaintext secrets
`backups/` holds `.env` copies from earlier hardening. Git-ignored, root-only,
but they should be deleted after any credential rotation.

### 15. Unverified credential-rotation items
Whether the previously exposed OpenRouter key was revoked, and whether the
dashboard password was rotated, is **owner-confirmed only** — not verifiable from
code. Both are listed in SECURITY.md.

### 16. Certificate renewal is Caddy-managed
Caddy handles ACME automatically; no monitoring is configured for renewal
failure. If DNS for both hostnames breaks, issuance/renewal will fail silently
until the dashboard is unreachable.

### 17. Budget is a soft boundary at the provider
The ₹100 guard prevents *new* calls once exhausted, but a single in-flight call
can slightly overshoot. Overshoot is bounded by one call's cost (fractions of a
paisa).

## Unverified

- Test coverage percentage (no coverage tooling configured).
- Behaviour on Python versions other than 3.12.
- SQLite journal mode in effect on the host.
- DuckDuckGo fallback behaviour under sustained use (undocumented rate limits).
- Long-term stability of Splice chart page structure (public HTML, may change).