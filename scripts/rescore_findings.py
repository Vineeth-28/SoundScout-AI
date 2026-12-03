#!/usr/bin/env python
"""Recompute findings' quality_score from stored evidence (deterministic).

Uses the same evidence-based ``quality_score()`` the research pipeline uses, read
only from columns already in the row. No LLM call, no API cost, and no new
metadata is inferred — historical rows simply get the score they would have been
given today from the same evidence.

Usage:
    python scripts/rescore_findings.py            # dry run (default)
    python scripts/rescore_findings.py --apply    # write the new scores
"""

from __future__ import annotations

import argparse
import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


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
    parser = argparse.ArgumentParser(description="Re-score findings quality deterministically")
    parser.add_argument("--apply", action="store_true", help="write changes (default: dry run)")
    parser.add_argument("--db", default=None, help="path to the SQLite database")
    args = parser.parse_args(argv)

    _load_env(os.path.join(PROJECT_ROOT, ".env"))
    from app.database import SoundScoutDB

    db_path = args.db or os.environ.get("SOUNDSCOUT_DB") or os.path.join(PROJECT_ROOT, "soundscout.db")
    db = SoundScoutDB(db_path)
    result = db.rescore_quality(apply=args.apply)

    mode = "APPLIED" if result["applied"] else ("DRY RUN" if not args.apply else "no changes")
    print(f"[rescore] {mode}")
    print(f"[rescore] rows={result['total']} changed={result['changed']} "
          f"avg {result['before_avg']} -> {result['after_avg']}")
    for s in result["sample"]:
        print(f"    id={s['id']}: {s['from']} -> {s['to']}")
    if not args.apply:
        print("[rescore] nothing written; re-run with --apply to save")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())