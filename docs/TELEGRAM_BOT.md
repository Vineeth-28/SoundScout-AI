# Telegram Bot & Reporting

SoundScout AI delivers **all** reports through one Telegram bot. Email code
exists but is deliberately not used for reports.

## Architecture

```mermaid
flowchart LR
    T1[research.timer<br/>00:00 IST] --> SR[scheduled_research.py]
    T2[weekly.timer<br/>Sun 09:00 IST] --> SRW[scheduled_research.py --weekly]
    SR --> B[build digest text]
    SRW --> RG[ReportGenerator<br/>reports/*.md + *.html]
    SRW --> B
    B --> N[Notifier]
    N -->|Bot API sendMessage| TG[Telegram chat]
    N --> L[logs/notifications.log]
```

Key properties:

- **Outbound only.** The bot sends messages; it does **not** poll for updates and
  has no webhook, so it has **no commands** (see below).
- **Never raises.** `Notifier.send()` swallows and logs failures so a broken
  notification can never abort a research run.
- **Secret redaction.** `redact_secrets()` scrubs token-shaped strings from every
  notification log line, including exception messages that embed the request URL.

## Configuration

| Variable | Required | Purpose |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | for Telegram | Bot token from BotFather |
| `TELEGRAM_CHAT_ID` | for Telegram | Destination chat |

Setup is performed **only** by `scripts/telegram_setup.py`:

| Subcommand | Effect |
|---|---|
| `status` | Shows whether token/chat-id are set (and character counts) — never the values |
| `set-token` | Hidden `getpass` prompt → format check → `getMe` verification → atomic `.env` write (mode 0600) |
| `set-chat-id` | Writes the chat id |
| `detect-chat-id [--write]` | Calls `getUpdates` and lists every chat that has messaged the bot (with last text/date); explains a 409 webhook conflict and an empty 24h window |
| `test` | Sends one message through `Notifier` and prints delivery status |

The token is **never** passed on the command line, never logged, and never
accepted through chat.

## Messages produced

### Daily digest (after the 00:00 IST research run)
Subject: `SoundScout AI: daily report ready (N findings)`.
Body includes:

- finding counts (total / free / verified),
- **Best discoveries** (ranked by quality then relevance),
- **Plugin & Max for Live Radar** section,
- **weekly budget line**,
- path to the generated report file.

On failure the subject is `SoundScout AI: research FAILED` with the return code
and attempt count.

### Weekly digest (Sunday 09:00 IST)
Subject: `SoundScout AI: weekly report (start → end)`.
Body includes:

- 7-day finding count and free count,
- **Best discoveries**,
- **Sample packs discovered this week**,
- **Sample Pack & Sound Trends** (Splice chart + spotlight),
- **Plugin & Max for Live Radar**,
- weekly budget line,
- report file path.

### Radar digest sections
`_radar_digest_text(db, top_n, compact)` emits, in full mode:

`New plugins` · `Plugin updates` · `Upcoming plugins` ·
`Official plugin discounts` · `Free plugins` ·
`Most relevant for bass music` · `New Max for Live devices` ·
`Free Max for Live devices` · `Watchlist updates`

The daily digest uses `compact=True` (new plugins, updates, free plugins, new
M4L, free M4L). Each item shows name, category, free/paid, genre, relevance and
the official link.

`Watchlist updates` lists watched radar items whose status became `update` — the
mechanism behind "alert me when a watched plugin gets a new version".

## Commands

**Not implemented, by explicit decision.** The brief listed `/plugins`,
`/pluginupdates`, `/freeplugins`, `/m4l`, `/freem4l`, `/watchlist`, `/radar`,
`/budget`; adding them requires an inbound polling process or webhook — i.e. a
new always-on service — which conflicts with the "no additional scheduled jobs"
constraint. The same information is delivered by the scheduled digests instead.

## Report files

`app/reports.py` (`ReportGenerator`) writes `soundscout_daily_<IST-date>.{md,html}`
and `soundscout_weekly_<date>.{md,html}` into `SOUNDSCOUT_REPORTS_DIR` (default
`reports/`), served read-only through `/reports/<filename>` and listed by
`/api/reports`.

## Error handling summary

| Failure | Behaviour |
|---|---|
| No token/chat configured | `Notifier` becomes a no-op that logs |
| Telegram HTTP error | Caught, logged (redacted), `send()` returns False |
| Report generation error | Logged; the digest is still attempted |
| Research failure | Digest reports the rc and attempt count |
| Token found in a log line | Scrubbed by `redact_secrets()` |