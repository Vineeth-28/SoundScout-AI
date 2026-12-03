# Dashboard

A deliberately small, two-view discovery dashboard. Single page
(`app/templates/index.html`) + `app/static/js/app.js` + `app/static/css/style.css`.
No framework, no build step, no bundler.

SoundScout is a **discovery and search hub**, not a downloader. It finds sounds
and opens the original site so you preview and download there yourself.

## Navigation

| Item | Purpose |
|---|---|
| **Sounds** | The home view: search your discoveries, jump to Freesound / Looperman, quick-search chips |
| **Favorites** | Everything you've bookmarked |

That is the entire navigation. The sidebar collapses off-canvas below 1024px and
is replaced by a two-item bottom bar below 680px.

## Sounds view

1. **Search & preview card**
   - A search box for a term (e.g. *reese bass*, *riddim growl*, *uk garage*).
   - **Search mine** — searches your own discovery catalogue.
   - **Freesound ↗** — opens `freesound.org/search/?q=<query>` in a new tab.
   - **Looperman ↗** — opens `looperman.com/loops/search?query=<query>` in a new tab.
     The query is always preserved and URL-encoded.
   - **Quick-search chips:** Bass · Growls · Reese · Wobble · UKG · Dubstep ·
     Riddim · One Shots · FX · Drum Loops · Analog Synths. A chip fills the search
     box and runs your local search, so you can then hit Freesound or Looperman.
   - A status line shows your total discoveries and the weekly API spend.
2. **Your discoveries** — your catalogue, newest first, with a **Get ↗** button on
   every card that opens the original source page, and a ☆ bookmark toggle.

## Favorites view

The bookmarked subset of your discoveries, same cards.

## Card anatomy

| Element | Source |
|---|---|
| Title | `title` |
| **Get ↗** | opens `source_url` in a new tab (preview/download on the original site) |
| ☆ / ★ | bookmark toggle (`POST /api/bookmark`) |
| Genre chip | `genre` or `category`, coloured per genre |
| Free / paid badge | `free_status` |
| Price, producer, sample count, licence, discovered date | respective columns |

## Status indicators

- Top bar: the current research state (`Idle` / `Running` / …).
- Sidebar foot: weekly spend vs the ₹100 cap — e.g. `₹3.79 / ₹100.00 this week`.

## What was removed (deliberately)

To keep the tool focused on discovery, these views were deleted in the final
simplification: Overview (charts/KPIs), Discovery Search (old tabbed version),
Sample Pack Intelligence, Weekly Sound Trends, AI Sound Analyzer, My Sound
Library, Radar, Research History, Reports, Settings & Budget.

The backing endpoints and tables for some of these still exist server-side (they
feed the daily research and the Telegram digests) but they are no longer part of
the UI. Notably the **AI Sound Analyzer is gone** because it was never genuine
audio DSP.

## Responsive behaviour

Verified with no horizontal overflow at 1920 / 1440 / 1280 / 1024 / 768 / 390 / 375.

| Breakpoint | Layout |
|---|---|
| ≥1024px | Fixed sidebar + workspace |
| <1024px | Off-canvas sidebar + scrim |
| <680px | Bottom navigation, single-column cards |

## Interaction notes

- All API calls go through `apiUrl()` (origin-relative), so the app works behind
  the nginx/Caddy proxy and even when opened with credentials in the URL.
- Bookmarking updates in place and refreshes the Favorites list only when it is
  visible — no page reloads.
- External links use `target="_blank" rel="noopener"`.
