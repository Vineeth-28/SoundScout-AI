# Architecture

## High-level topology

```mermaid
flowchart TB
    subgraph Client
        B[Browser / iPhone]
    end
    subgraph VPS["VPS (single host)"]
        C[Caddy<br/>:80 / :443 TLS]
        F[Flask dashboard<br/>127.0.0.1:8000]
        DB[(SQLite<br/>soundscout.db)]
        S[(SearXNG<br/>127.0.0.1:8888)]
        R[Research engine]
        RAD[Radar engine]
        REP[Report generator]
        TM1[soundscout-research.timer<br/>00:00 IST]
        TM2[soundscout-weekly.timer<br/>Sun 09:00 IST]
        FS[reports/ · logs/]
    end
    subgraph External
        OR[OpenRouter API]
        TG[Telegram Bot API]
        WEB[Developer / marketplace / chart sites]
    end

    B -->|HTTPS + Basic auth| C --> F
    F --> DB
    F -->|spawn subprocess| R
    R --> S
    R --> WEB
    R --> OR
    RAD --> S
    RAD --> WEB
    R --> DB
    RAD --> DB
    TM1 -->|systemd oneshot| R
    TM2 -->|systemd oneshot| REP
    REP --> DB
    REP --> FS
    REP -->|digest| TG
    R -.->|daily digest| TG
```

Only Caddy listens publicly. The Flask app binds to loopback and is never
exposed directly. All state lives in one SQLite file.

## Process model

There is exactly **one long-running Python process** — the Flask dashboard
(`scripts/dashboard_server.py`, started by `soundscout-dashboard.service`).
Everything else is short-lived:

- **Research session** — spawned as a detached subprocess by `POST /api/run`, or
  started by `soundscout-research.service` on the timer. Bounded by rounds and
  duration, single-flight via `flock` on `logs/overnight.lock`.
- **Radar scan** — spawned by `POST /api/radar/scan` or `scripts/radar_scan.py`,
  single-flight via `flock` on `logs/radar.lock`.
- **Weekly report** — `soundscout-weekly.service` runs
  `scheduled_research.py --weekly` (no research, just report + digest).

## Request flow (dashboard)

```mermaid
sequenceDiagram
    participant U as Browser
    participant C as Caddy
    participant F as Flask
    participant D as SQLite
    U->>C: GET / (Basic auth)
    C->>F: proxy 127.0.0.1:8000
    F->>F: requires_auth (401 on failure, rate-limited)
    F-->>U: index.html (single page shell)
    U->>C: GET /api/status every ~3s
    C->>F: proxy
    F->>D: read research_status + totals
    F-->>U: JSON
```

The frontend is a single `index.html` containing all 11 views; JavaScript swaps
`.view-panel.active`, loads data per view via `VIEW_LOADERS`, and never reloads
the page. All API calls go through `apiUrl()` (origin-relative) so the app works
behind the proxy and with credentials in the URL.

## Research pipeline (AI path)

```mermaid
flowchart LR
    A[Topic: genre × resource type] --> B[SearXNG query]
    B --> C[Raw results]
    C --> D[URL validation + reachability]
    D --> E[Dedupe vs DB]
    E --> F[Page text extract]
    F --> G[OpenRouter LLM<br/>classify + score]
    G --> H[Normalise to fixed vocab]
    H --> I[Evidence-based quality score]
    I --> J[Insert finding]
    J --> K[Status/progress update]
```

Budget is charged on every LLM call (`OpenRouterClient.guard`), so the pipeline
stops cleanly with `BudgetExceededError` when the weekly cap is reached.

## Radar pipeline (no-AI path)

```mermaid
flowchart LR
    Q[Query list per kind] --> S[SearXNG]
    S --> G{Deny gate<br/>is_denied}
    G -->|blocked| X[dropped<br/>never fetched]
    G -->|allowed| P[Optional page fetch<br/>bounded + rate-limited]
    P --> R[Deterministic parse<br/>formats/OS/price/version/status]
    R --> U[Upsert by dedupe_key]
    U --> N[new / update / dupe]
```

Because parsing is deterministic, a radar scan performs **zero LLM calls** and
therefore adds **zero** API spend. That is the reason the radar can run on every
scheduled pass without touching the ₹100 budget.

## Data flow between subsystems

```mermaid
flowchart TB
    findings[(findings)] --> api[/api/findings/]
    findings --> packs[/api/samplepacks/]
    findings --> nl[/api/search/nl/]
    findings --> reports[ReportGenerator]
    radar[(radar_items)] --> rap[/api/radar/]
    radar --> digests[scheduled_research digests]
    trends[(trend_snapshots)] --> tr[/api/trends/]
    library[(library_items)] --> lib[/api/library/]
    watch[(radar_watchlist)] --> rap
    findings --> digests
```

## Database interactions

`app/database.py` (`SoundScoutDB`) is the only data-access layer. It opens a new
`sqlite3` connection per operation (timeout 30s), creates tables and runs
additive `ALTER TABLE` migrations on construction. There is no ORM and no
connection pool; SQLite's file lock plus short-lived connections keep it safe for
this single-writer workload.

## AI workflow detail

1. `ResearchPipeline` builds a prompt containing the page text and the fixed
   vocabularies.
2. `OpenRouterClient.chat_json()` calls OpenRouter with `response_format` JSON,
   retrying empty responses (`empty_retries`).
3. The response is normalised by `app/research/intelligence.py`: values outside
   the vocabulary are dropped, so the model cannot invent a genre or licence.
4. `quality_score()` is computed locally from evidence, not taken from the model.

## Failure handling

| Failure | Behaviour |
|---|---|
| SearXNG down | Falls back to DuckDuckGo; per-query error counted, run continues |
| Page fetch 403/timeout | Item still parsed from the search snippet; error counted |
| LLM empty response | Retried up to `empty_retries`, then the result is skipped |
| Budget exhausted | `BudgetExceededError` → session stops, marked in status |
| Telegram failure | `Notifier.send()` never raises; failure is logged |
| Report generation failure | Logged; the run still completes |
| Dashboard auth failure | 401, rate-limited per client IP after N attempts |

## Deployment architecture

```mermaid
flowchart LR
    INET((Internet)) -->|443| CADDY[Caddy<br/>auto-HTTPS]
    CADDY -->|127.0.0.1:8000| FLASK[Flask dashboard]
    CADDY -->|/reports/*| FLASK
    SYS[systemd] --> FLASK
    SYS --> T1[research.timer]
    SYS --> T2[weekly.timer]
```

See [DEPLOYMENT.md](DEPLOYMENT.md) for units, ports and restart procedures.