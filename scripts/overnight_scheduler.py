#!/usr/bin/env python3
"""Overnight research scheduler for SoundScout AI.

Runs ONE research pass per invocation:

* search (SearXNG only) -> fetch (require-fetched, no snippet fallback)
  -> classify/score (OpenRouter) -> deduplicate -> save -> daily reports
* topic rotates by day-of-year across TOPICS
* deduplicates against existing DB rows (by source_url and normalised title)
* never deletes existing DB rows
* writes daily Markdown + HTML reports into reports/
* logs to logs/overnight_<date>.log and to stdout (captured by cron)
* a wall-clock timeout (SIGALRM) guarantees the run cannot hang until 09:00

Invoked by cron via scripts/run_overnight.sh (which adds flock + `timeout`).
"""

from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import os
import re
import signal
import sys
import traceback
from zoneinfo import ZoneInfo

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

from app.ai.openrouter_client import API_KEY_ENV, DEFAULT_MODEL, OpenRouterClient  # noqa: E402
from app.ai.research_pipeline import ResearchPipeline  # noqa: E402
from app.database import SoundScoutDB  # noqa: E402
from app.reports import ReportGenerator  # noqa: E402
from app.websearch.searxng import SearXNGSearch  # noqa: E402

IST = ZoneInfo("Asia/Kolkata")
LOG_DIR = os.path.join(PROJECT_ROOT, "logs")
DEFAULT_DB = os.path.join(PROJECT_ROOT, "soundscout.db")

# (default category label, search topic) - rotated by day of year.
TOPICS = [
    ("UK Bass", "UK bass sample pack"),
    ("UK Garage", "UK garage sample pack"),
    ("Dubstep", "Dubstep Riddim sample pack 2026"),
    ("Analog Bass", "gritty analog bass sample pack"),
    ("Synth Presets", "Serum presets sound design pack"),
    ("Plugins", "VST plugin free deal 2026"),
    ("Industry News", "underground electronic music industry news"),
]

_LOG_FH = None


class _Timeout(Exception):
    pass


def _on_alarm(signum, frame):  # noqa: ANN001
    raise _Timeout()


def log(message: str) -> None:
    stamp = dt.datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S IST")
    line = f"[{stamp}] {message}"
    print(line, flush=True)
    if _LOG_FH is not None:
        _LOG_FH.write(line + "\n")
        _LOG_FH.flush()


def normalize_title(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).strip()


def dedupe_against_db(db, findings):
    """Drop findings whose source_url or normalised title already exists."""
    existing = db.get_all_findings()
    urls = {f.get("source_url", "") for f in existing}
    titles = {normalize_title(f.get("title", "")) for f in existing}
    kept = []
    for f in findings:
        url = f.get("source_url", "")
        title = normalize_title(f.get("title", ""))
        if not url or url in urls or (title and title in titles):
            continue
        urls.add(url)
        titles.add(title)
        kept.append(f)
    return kept


def run(args) -> int:
    now = dt.datetime.now(IST)
    day = now.date()

    if args.topic:
        label, topic = (args.category or "general"), args.topic
    else:
        idx = day.timetuple().tm_yday % len(TOPICS)
        label, topic = TOPICS[idx]

    log("=" * 68)
    log(f"Overnight run start  ({day.isoformat()})")
    log(f"Topic     : {topic}  [category={label}]")
    log(f"Model     : {args.model}")
    log(f"Mode      : SearXNG-only, require-fetched, max_findings={args.max_findings}")

    if not os.environ.get(API_KEY_ENV):
        log(f"FATAL: {API_KEY_ENV} is not set")
        return 2

    client = OpenRouterClient(model=args.model)
    db = SoundScoutDB(args.db)
    before = db.count_findings()
    log(f"DB        : {args.db} (before: {before} findings)")

    pipeline = ResearchPipeline(
        client, db=db, searcher=SearXNGSearch(),
        max_pages=args.max_pages, require_fetched=True,
    )
    findings = pipeline.research(
        topic, category=label,
        max_results=args.max_results, max_pages=args.max_pages,
        save=False, max_findings=args.max_findings,
    )
    for url, err in getattr(pipeline, "errors", []):
        log(f"  - skipped page: {url} :: {err}")
    verified = [f for f in findings if f.get("verified")]
    log(f"Fetched findings: {len(findings)} (verified: {len(verified)})")

    fresh = dedupe_against_db(db, verified)
    log(f"New after dedupe: {len(fresh)} (skipped {len(verified) - len(fresh)} duplicates)")

    inserted = 0
    if not args.dry_run:
        for f in fresh:
            if db.insert_finding(
                source_url=f["source_url"], title=f["title"],
                description=f.get("description", ""), price=f.get("price", ""),
                free_status=f.get("free_status", "unknown"),
                relevance_score=f.get("relevance_score", 0.0),
                category=f.get("category", label), verified=1,
            ):
                inserted += 1
                log(f"  + saved [{f['category']}] {f['title'][:70]}  {f['source_url']}")
    else:
        log("(dry-run: not saving)")

    after = db.count_findings()
    log(f"Saved {inserted} new finding(s). DB now {after} findings.")

    # ---- daily reports ------------------------------------------------ #
    gen = ReportGenerator(db_path=args.db)
    md = gen.generate_markdown_report(filename=f"soundscout_daily_{day.isoformat()}.md")
    html = gen.generate_html_report(filename=f"soundscout_daily_{day.isoformat()}.html")
    log(f"Markdown report: {md}")
    log(f"HTML report    : {html}")
    log(f"Run complete in {(dt.datetime.now(IST) - now).total_seconds():.0f}s")
    return 0


def main() -> int:
    global _LOG_FH
    ap = argparse.ArgumentParser(description="SoundScout AI overnight scheduler")
    ap.add_argument("--topic", help="override the rotated topic")
    ap.add_argument("--category", default=None)
    ap.add_argument("--max-results", type=int, default=12)
    ap.add_argument("--max-pages", type=int, default=10)
    ap.add_argument("--max-findings", type=int, default=6)
    ap.add_argument("--timeout", type=int, default=2400,
                    help="wall-clock timeout in seconds (default 40 min)")
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--model", default=os.environ.get("OPENROUTER_MODEL", DEFAULT_MODEL))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    os.makedirs(LOG_DIR, exist_ok=True)
    logfile = os.path.join(
        LOG_DIR, f"overnight_{dt.datetime.now(IST).date().isoformat()}.log"
    )
    _LOG_FH = open(logfile, "a", encoding="utf-8")

    # Prevent overlapping runs (also enforced by flock in the wrapper).
    lock_path = os.path.join(LOG_DIR, "scheduler.lock")
    lock_fh = open(lock_path, "w")
    try:
        fcntl.flock(lock_fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        log("Another scheduler run is already in progress; exiting.")
        return 3

    signal.signal(signal.SIGALRM, _on_alarm)
    signal.alarm(args.timeout)
    try:
        return run(args)
    except _Timeout:
        log(f"TIMEOUT after {args.timeout}s - aborting run")
        return 4
    except Exception:  # noqa: BLE001
        log("UNHANDLED ERROR:\n" + traceback.format_exc())
        return 1
    finally:
        signal.alarm(0)


if __name__ == "__main__":
    raise SystemExit(main())
