# Dashboard Features

Single-page application: `app/templates/index.html` + `app/static/js/app.js` +
`app/static/css/style.css`. No framework, no build step. Navigation is
hash-routed (`navigate(name)`) and each view declares a loader in `VIEW_LOADERS`;
only the active `<section class="view-panel">` is displayed, and the page never
reloads.

## Layout & navigation

| Region | Behaviour |
|---|---|
| **Sidebar** | 11 sections with inline-SVG icons. Fixed on desktop, off-canvas (with scrim) below 1024px |
| **Top bar** | Global search, live status pill, budget pill, "Find Me a Sound", settings shortcut |
| **Right rail** | ≥1440px only: live research status + recently bookmarked |
| **Bottom nav** | <680px: Home · Search · Packs · Faves · More |
| **Responsive** | Verified with no horizontal overflow at 1920/1440/1280/1024/768/390/375 |

## Views

### 1. Overview
- **8 KPIs:** total, new today, this week, saved packs, bookmarked, avg quality,
  weekly spend, remaining budget.
- **Live research card:** state badge, progress bar, round/category/phase,
  discovered/saved/errors, and a collapsible "More details" block
  (searches, sources, duplicates, rejected, started, elapsed, schedule, topic).
- **Three charts:** genre distribution, quality distribution (0–10), research
  activity (last 30 days) — lightweight inline SVG.
- **Top creators** + **Recently discovered (latest 5)**.
- **Start research:** configurable rounds / duration / results-per-round /
  pages-per-round plus genre and resource-type chip selection, with
  **Start** / **Stop** controls.
- **New discoveries (today)** list.

### 2. Discovery Search
- **Natural-language bar** — describe a sound ("raw gritty analog bass for UKG");
  the deterministic interpreter shows parsed signals (genre / type / free /
  keywords) as chips and ranks matches. **No LLM call, no API cost.**
- **Find free & licensed sounds** — a search box with **Search sounds (in-app)**
  (a live Freesound search returning playable previews, licence and a link to the
  sound page) plus launcher buttons that open **Freesound / Loopmasters / Splice /
  Looperman** in a new tab with the query pre-filled.
- **Your discoveries** — filtered result list with a collapsible advanced filter
  panel: category, price, verified, date, max price, min relevance, tag, genre,
  sound type, creator, source, bookmarked-only, sort.
- **Cards** carry genre colour, tags, meta (rel/qual/free/price/formats/samples/
  producer/licence), a **Get ↗** button (opens the official source) and
  ☆ bookmark + ＋ library controls.

### 3. Sample Pack Intelligence
Searchable sample-pack view (packs/presets/plugins or rows with a sample count)
with pack-specific filters, facet chips and the same card controls.

### 4. Weekly Sound Trends
- **Trending packs** from the official Splice chart: rank, creator, sample
  count, movement arrow, score, genre chip.
- **New this week** and **Biggest movers** panels. Both honestly state
  "first snapshot — comparisons start next week" until a second snapshot exists.
- **Genre spotlight** — keyword-matched from the official chart (labelled as
  matched, never as an official per-genre chart).
- **Newly released packs** — last 7 days from your own research.

### 5. AI Sound Analyzer *(partial)*
Attribute-based matching: pick character chips (dark, metallic, distorted, warm,
clean, aggressive, gritty, wet, raw, analog, sub, growl, wobble, reese) plus
genre/sound-type/price and it ranks your discoveries. **No audio DSP** — the
audio stack (numpy/librosa/ffmpeg) is not installed, and the UI says so rather
than faking an analysis.

### 6. My Sound Library
Saved items with your own **status** (Want / Owned / Passed) and a **note**, plus
status filter chips and Remove. Metadata only — no files are uploaded.

### 7. Radar (plugins + Max for Live)
- **Segmented control:** Plugins / Max for Live.
- **Chips:** All · New releases · Updates · Upcoming · Discounts · Free · Paid ·
  Products only · Watchlist.
- **Filters:** category, genre, OS, format, developer, search, sort, Since (date).
- **8 KPI stats** plus a **Recently discovered (latest 5)** strip.
- **Cards** show badges (NEW/UPDATED/UPCOMING/DISCOUNT/FREE/PAID/HIGH
  RELEVANCE/ARTICLE), category, genre, developer, version, release date, OS,
  formats, price, discount, source attribution ("via <domain>"), a relevance
  bar, ☆ watchlist and Follow-developer, plus a **Get ↗** official link.
- **Scan now** launches a bounded radar scan in the background.

### 8. Favorites
Bookmarked findings (populated once you bookmark something).

### 9. Research History
Per-session table (started/ended/state/rounds/found/saved/dup/errors/trigger),
a per-session topic breakdown, and daily research history.

### 10. Reports
Lists generated daily/weekly report files (MD + HTML) with size and modified
time, linked to `/reports/<filename>`.

### 11. Settings & Budget
Read-only: weekly budget (spent / remaining / cap / calls) and the research
schedule (daily 00:00 IST 15 min · Saturday 60 min · weekly report Sun 09:00 IST).

## Shared UI components

| Component | Used by |
|---|---|
| `findingCard()` | search, packs, favorites, library, overview, trends |
| `radarCard()` | radar (both kinds) |
| Filter chips + `.filter-pill` active-filter summary | search, packs, radar |
| `toast()` | bookmark/library/watchlist/follow/scan feedback |
| Skeleton loaders, empty states, error states | every view |

## Interaction notes

- All API calls use `apiUrl()` (origin-relative) so the app works behind the
  proxy and even when opened with credentials in the URL.
- Bookmark / library / watchlist actions update in place and refresh only the
  affected lists — no page reloads.
- `renderParsed()` is used by both the NL search and the "Find Me a Sound" modal.
