#!/usr/bin/env python3
"""CLI entry point for the SoundScout AI overnight research workflow.

Owns the single-flight lock so that cron launches AND dashboard "Run Research
Now" presses can never overlap. Invoked by ``scripts/run_overnight.sh`` (cron)
and by the dashboard's manual trigger.

Exit codes:
    0  workflow completed (even if some individual rounds failed)
    2  configuration error (e.g. missing OPENROUTER_API_KEY)
    3  another run already holds the lock (no overlap)
"""

from __future__ import annotations

import argparse
import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

from app import research_runner as rr  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="SoundScout AI overnight research workflow")
    ap.add_argument("--rounds", type=int, default=None,
                    help="topics per cycle (default: all 7)")
    ap.add_argument("--cycles", type=int, default=1,
                    help="how many times to repeat the rotation (default 1)")
    ap.add_argument("--trigger", default="cron", choices=["cron", "manual"])
    ap.add_argument("--max-results", type=int, default=12)
    ap.add_argument("--max-pages", type=int, default=10)
    ap.add_argument("--max-findings", type=int, default=6)
    ap.add_argument("--round-timeout", type=int, default=rr.DEFAULT_ROUND_TIMEOUT)
    ap.add_argument("--total-budget", type=int, default=rr.DEFAULT_TOTAL_BUDGET)
    ap.add_argument("--db", default=rr.DEFAULT_DB)
    ap.add_argument("--model", default=os.environ.get("OPENROUTER_MODEL"))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-reports", action="store_true")
    args = ap.parse_args()

    lock_fh = rr.acquire_lock()
    if lock_fh is None:
        print("[workflow] another research run is already in progress; exiting.",
              flush=True)
        return 3

    logger = rr._Logger()
    try:
        summary = rr.run_workflow(
            db_path=args.db, rounds=args.rounds, cycles=args.cycles,
            trigger=args.trigger, max_results=args.max_results,
            max_pages=args.max_pages, max_findings=args.max_findings,
            round_timeout=args.round_timeout, total_budget=args.total_budget,
            model=args.model, dry_run=args.dry_run,
            generate_reports_flag=not args.no_reports, logger=logger,
        )
        return 0 if summary["state"] != "Failed" or summary["completed"] else 0
    finally:
        logger.close()
        try:
            lock_fh.close()
        except Exception:  # noqa: BLE001
            pass


if __name__ == "__main__":
    raise SystemExit(main())
