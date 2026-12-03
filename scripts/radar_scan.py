#!/usr/bin/env python
"""Bounded Plugin + Max for Live radar scan.

Uses the local SearXNG instance + page extraction only -- deterministic parsing,
so a scan spends NO API budget. Single-flight via an exclusive flock, so it can
safely be launched from the dashboard or the existing research/report jobs.
"""

from __future__ import annotations

import argparse
import fcntl
import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

LOGS_DIR = os.path.join(PROJECT_ROOT, "logs")
LOCK_PATH = os.path.join(LOGS_DIR, "radar.lock")


def _load_env(path):
    try:
        for line in open(path):
            line = line.strip()
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k, v)
    except OSError:
        pass


def main(argv=None):
    parser = argparse.ArgumentParser(description="Plugin / Max for Live radar scan")
    parser.add_argument("--kind", choices=["plugin", "m4l", "all"], default="all")
    parser.add_argument("--max-results", type=int, default=8)
    parser.add_argument("--max-pages", type=int, default=40)
    parser.add_argument("--no-pages", action="store_true",
                        help="skip page fetches (search snippets only)")
    args = parser.parse_args(argv)

    _load_env(os.path.join(PROJECT_ROOT, ".env"))
    os.makedirs(LOGS_DIR, exist_ok=True)

    lock = open(LOCK_PATH, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("[radar] another scan is already running; exiting")
        return 3

    from app.database import SoundScoutDB
    from app.radar.discover import RadarDiscovery

    db_path = os.environ.get("SOUNDSCOUT_DB") or os.path.join(PROJECT_ROOT, "soundscout.db")
    db = SoundScoutDB(db_path)
    disc = RadarDiscovery(db, log=lambda m: print("[radar]", m, flush=True))
    counts = disc.run(kind=args.kind, max_results=args.max_results,
                      max_pages=args.max_pages, fetch_pages=not args.no_pages)
    print("[radar] scan complete: %s" % counts, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
