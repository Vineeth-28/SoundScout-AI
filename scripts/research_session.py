#!/usr/bin/env python3
"""Run ONE controlled, finite SoundScout AI research session.

This is the entry point the dashboard "Start Research" button invokes. A
session:

* runs a bounded number of rounds (default 3) or until a duration limit
  (default 15 minutes) - whichever comes first - and then stops;
* never schedules, loops, recurs, or restarts itself;
* starts ONLY when explicitly invoked (no cron, no startup hook);
* takes a single-flight ``flock`` so two sessions can never overlap.

Exit codes:
    0  session finished (Completed / Stopped / nothing to do)
    1  session failed
    2  configuration error (missing OPENROUTER_API_KEY)
    3  another session already holds the lock
"""

from __future__ import annotations

import argparse
import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

from app import research_runner as rr  # noqa: E402
from app.ai.openrouter_client import API_KEY_ENV, DEFAULT_MODEL, OpenRouterClient  # noqa: E402
from app.database import SoundScoutDB  # noqa: E402
from app.research.budget import WeeklyBudget  # noqa: E402
from app.research.session import ResearchSession  # noqa: E402
from app.research.topics import session_defaults  # noqa: E402
from app.websearch.extract import PageExtractor  # noqa: E402
from app.websearch.searxng import SearXNGSearch  # noqa: E402


def _resolve_duration(args, defaults) -> int:
    if args.duration is not None:
        return int(args.duration)
    if args.duration_minutes is not None:
        return int(args.duration_minutes * 60)
    return int(defaults.get("duration_minutes", 15)) * 60


def main() -> int:
    defaults = session_defaults()
    ap = argparse.ArgumentParser(description="SoundScout AI controlled research session")
    ap.add_argument("--rounds", type=int, default=None,
                    help=f"number of rounds (default {defaults['rounds']})")
    ap.add_argument("--duration", type=int, default=None,
                    help="maximum session length in seconds")
    ap.add_argument("--duration-minutes", type=float, default=None,
                    help=f"maximum session length in minutes (default {defaults['duration_minutes']})")
    ap.add_argument("--categories", default="",
                    help="comma-separated genres/resource types to research")
    ap.add_argument("--max-results", type=int, default=defaults.get("max_results", 12))
    ap.add_argument("--max-pages", type=int, default=defaults.get("max_pages", 8))
    ap.add_argument("--max-findings", type=int, default=defaults.get("max_findings", 5))
    ap.add_argument("--trigger", default="manual", choices=["manual", "dashboard", "cron"])
    ap.add_argument("--db", default=rr.DEFAULT_DB)
    ap.add_argument("--model", default=os.environ.get("OPENROUTER_MODEL"))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-budget", action="store_true",
                    help="disable the weekly API budget guard (not recommended)")
    args = ap.parse_args()

    lock_fh = rr.acquire_lock()
    if lock_fh is None:
        print("[session] another research session is already in progress; exiting.",
              flush=True)
        return 3

    logger = rr._Logger()
    try:
        rr.load_env_file()
        if not os.environ.get(API_KEY_ENV):
            logger.log(f"FATAL: {API_KEY_ENV} is not set; cannot run research.")
            return 2

        categories = [c.strip() for c in (args.categories or "").split(",") if c.strip()]
        rounds = args.rounds if (isinstance(args.rounds, int) and args.rounds > 0) else defaults["rounds"]
        duration = _resolve_duration(args, defaults)

        db = SoundScoutDB(args.db)
        client = OpenRouterClient(
            model=args.model or os.environ.get("OPENROUTER_MODEL", DEFAULT_MODEL)
        )
        budget = None if args.no_budget else WeeklyBudget()
        session = ResearchSession(
            db, client, SearXNGSearch(), PageExtractor(),
            rounds=rounds, duration=duration, categories=categories,
            max_results=args.max_results, max_pages=args.max_pages,
            max_findings=args.max_findings, trigger=args.trigger,
            logger=logger, dry_run=args.dry_run, budget=budget,
        )
        summary = session.run()
        logger.log(
            f"session result: state={summary['state']} rounds_run={summary['rounds_run']} "
            f"new_findings={summary['new_findings']}"
        )
        return 0 if summary["state"] in ("Completed", "Stopped", "Idle") else 1
    finally:
        logger.close()
        try:
            lock_fh.close()
        except Exception:  # noqa: BLE001
            pass


if __name__ == "__main__":
    raise SystemExit(main())
