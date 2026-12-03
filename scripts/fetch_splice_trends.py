#!/usr/bin/env python3
"""Fetch the official Splice weekly charts and store a dated snapshot (Phase 6).

Runs a best-effort fetch of Splice's **public** charts and writes a snapshot the
dashboard and the Sunday report read back. If every chart fails (offline, layout
change) it exits non-zero and stores nothing — it never invents a ranking.

Exit codes: 0 ok, 1 no data captured, 2 unexpected error.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from zoneinfo import ZoneInfo

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

from app import research_runner as rr  # noqa: E402
from app.database import SoundScoutDB  # noqa: E402
from app.trends.splice import CHARTS, collect  # noqa: E402

IST = ZoneInfo("Asia/Kolkata")
DEFAULT_DB = os.path.join(PROJECT_ROOT, "soundscout.db")


def main() -> int:
    ap = argparse.ArgumentParser(description="Fetch Splice weekly trends")
    ap.add_argument("--charts", default="packs,labels",
                    help="comma-separated chart keys (default: packs,labels)")
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--source", default="splice")
    ap.add_argument("--date", default=None, help="snapshot date YYYY-MM-DD (default today IST)")
    ap.add_argument("--print", action="store_true", help="print the captured rows")
    args = ap.parse_args()

    rr.load_env_file()
    charts = [c.strip() for c in args.charts.split(",") if c.strip() in CHARTS]
    snapshot_date = args.date or dt.datetime.now(IST).strftime("%Y-%m-%d")

    try:
        data = collect(charts=charts)
    except Exception as exc:  # noqa: BLE001
        print(f"[trends] FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    if not data:
        print("[trends] no verified chart data captured (nothing stored)", file=sys.stderr)
        return 1

    db = SoundScoutDB(args.db)
    total = 0
    for chart, rows in data.items():
        n = db.save_trend_snapshot(rows, source=args.source, chart=chart,
                                   snapshot_date=snapshot_date)
        total += n
        print(f"[trends] {chart}: stored {n} rows for {snapshot_date}")
        if args.print:
            print(json.dumps(rows[:5], indent=2))
    print(f"[trends] done ({total} rows across {len(data)} chart(s))")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
