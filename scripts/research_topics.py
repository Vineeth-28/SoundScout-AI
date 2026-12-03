#!/usr/bin/env python3
"""Run the SoundScout AI research pipeline for one or more topics.

Examples
--------
    # Dry run (no DB writes, no report) - still spends a little credit on the model:
    .venv/bin/python scripts/research_topics.py "free Serum presets"

    # Save findings into a database and generate Markdown + HTML reports:
    .venv/bin/python scripts/research_topics.py "UK garage sample packs" \
        --save --db /opt/soundscout-ai/soundscout.db --reports

This script makes LIVE web + model calls and therefore needs a valid
``OPENROUTER_API_KEY``. It never prints the key.
"""

from __future__ import annotations

import argparse
import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

from app.ai.openrouter_client import API_KEY_ENV, DEFAULT_MODEL, OpenRouterClient  # noqa: E402
from app.ai.research_pipeline import ResearchPipeline  # noqa: E402
from app.database import SoundScoutDB  # noqa: E402
from app.reports import ReportGenerator  # noqa: E402

DEFAULT_DB = os.path.join(PROJECT_ROOT, "soundscout.db")


def main() -> int:
    parser = argparse.ArgumentParser(description="SoundScout AI research runner")
    parser.add_argument("topics", nargs="+", help="one or more research topics")
    parser.add_argument("--category", default="general")
    parser.add_argument("--max-results", type=int, default=5)
    parser.add_argument("--max-pages", type=int, default=3)
    parser.add_argument("--save", action="store_true", help="write findings to the database")
    parser.add_argument("--reports", action="store_true", help="generate MD + HTML reports")
    parser.add_argument("--db", default=DEFAULT_DB, help="database path (default: production DB)")
    parser.add_argument("--model", default=os.environ.get("OPENROUTER_MODEL", DEFAULT_MODEL))
    args = parser.parse_args()

    if not os.environ.get(API_KEY_ENV):
        print(f"[FAIL] {API_KEY_ENV} is not set; cannot run live research.")
        return 2

    client = OpenRouterClient(model=args.model)
    db = SoundScoutDB(args.db) if (args.save or args.reports) else None
    pipeline = ResearchPipeline(client, db=db)

    for topic in args.topics:
        print(f"\n=== Researching: {topic!r} ===")
        findings = pipeline.research(
            topic,
            category=args.category,
            max_results=args.max_results,
            max_pages=args.max_pages,
            save=args.save,
        )
        print(f"    {len(findings)} relevant finding(s)")
        for f in findings:
            print(f"      - [{f['category']}] {f['title']} ({f['price']}, "
                  f"rel={f['relevance_score']:.1f}) {f['source_url']}")

    if args.reports and db is not None:
        gen = ReportGenerator(db_path=args.db)
        md = gen.generate_markdown_report()
        html = gen.generate_html_report()
        print(f"\nMarkdown report: {md}")
        print(f"HTML report    : {html}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
