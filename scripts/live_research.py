#!/usr/bin/env python3
"""Run the SoundScout AI pipeline LIVE and end to end.

search -> fetch/extract -> classify + score (OpenRouter) -> save -> report

Search backends (default order): SearXNG (primary) -> DuckDuckGo (fallback)
-> optional seeded URLs. Use ``--searxng-only`` for a pure SearXNG run.

Usage notes
-----------
* ``--searxng-only``  use ONLY the local SearXNG JSON API (no DDG, no seeds).
* ``--require-fetched`` skip any page that cannot actually be fetched, instead
  of classifying it from its search snippet (no snippet fallback). Findings
  saved this way are marked ``verified``.
* ``--max-findings``  stop once this many relevant findings are collected.

Only findings the model marks as relevant are saved. The API key is read from
``OPENROUTER_API_KEY`` and never printed. Keep ``--max-pages`` small to stay
within budget (each fetched page = one model call).

Example
-------
    OPENROUTER_API_KEY=... .venv/bin/python scripts/live_research.py \
        --topic "UK Bass sample pack" --searxng-only --require-fetched \
        --max-findings 5 --save --reports
"""

from __future__ import annotations

import argparse
import json
import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

from app.ai.openrouter_client import API_KEY_ENV, DEFAULT_MODEL, OpenRouterClient  # noqa: E402
from app.ai.research_pipeline import ResearchPipeline  # noqa: E402
from app.database import SoundScoutDB  # noqa: E402
from app.reports import ReportGenerator  # noqa: E402
from app.websearch.searxng import SearXNGSearch  # noqa: E402
from app.websearch.search import (  # noqa: E402
    DuckDuckGoSearch,
    FallbackSearch,
    SearchBlocked,
    SeededSearch,
)

DEFAULT_DB = os.path.join(PROJECT_ROOT, "soundscout.db")
DEFAULT_SEEDS = os.path.join(PROJECT_ROOT, "data", "live_seeds.json")

VERIFY_UA = "Mozilla/5.0 (X11; Linux x86_64) Chrome/124.0 Safari/537.36"


def load_seeds(path: str):
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    return data.get("results", data) if isinstance(data, dict) else data


def check_reachable(url: str, timeout: float = 15) -> str:
    """Return a short reachability status for a source URL."""
    import requests

    try:
        resp = requests.get(
            url, timeout=timeout, allow_redirects=True,
            headers={"User-Agent": VERIFY_UA, "Accept": "text/html,*/*;q=0.8"},
        )
        return f"HTTP {resp.status_code}"
    except requests.RequestException as exc:
        return f"{type(exc).__name__}"


def main() -> int:
    ap = argparse.ArgumentParser(description="SoundScout AI live research runner")
    ap.add_argument("--topic", default="UK Bass / UK Garage sample pack")
    ap.add_argument("--category", default="general")
    ap.add_argument("--max-results", type=int, default=12)
    ap.add_argument("--max-pages", type=int, default=10,
                    help="max pages to fetch + classify (each fetched page = one model call)")
    ap.add_argument("--max-findings", type=int, default=5)
    ap.add_argument("--searxng-only", action="store_true",
                    help="use ONLY SearXNG; no DuckDuckGo, no seeded URLs")
    ap.add_argument("--require-fetched", action="store_true",
                    help="skip pages that cannot be fetched (no snippet fallback)")
    ap.add_argument("--seeds", default=DEFAULT_SEEDS)
    ap.add_argument("--no-seeds-fallback", action="store_true")
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--model", default=os.environ.get("OPENROUTER_MODEL", DEFAULT_MODEL))
    ap.add_argument("--save", action="store_true", help="persist verified findings to the DB")
    ap.add_argument("--reports", action="store_true", help="generate MD + HTML reports")
    ap.add_argument("--max-chars", type=int, default=4000)
    ap.add_argument("--no-verify", action="store_true",
                    help="skip the source-reachability check")
    args = ap.parse_args()

    if not os.environ.get(API_KEY_ENV):
        print(f"[FAIL] {API_KEY_ENV} is not set; cannot run live research.")
        return 2

    client = OpenRouterClient(model=args.model)
    db = SoundScoutDB(args.db)

    # ---- Build the search backend -------------------------------------- #
    if args.searxng_only:
        searcher = SearXNGSearch()
        backend_desc = "SearXNG only (no DDG, no seeds)"
        search_probes = [("SearXNG", SearXNGSearch())]
    else:
        searchers = [SearXNGSearch(), DuckDuckGoSearch()]
        seed_searcher = None
        if not args.no_seeds_fallback and args.seeds and os.path.isfile(args.seeds):
            seed_searcher = SeededSearch(load_seeds(args.seeds))
            searchers.append(seed_searcher)
        searcher = FallbackSearch(searchers)
        backend_desc = "SearXNG -> DuckDuckGo" + (" -> Seeds" if seed_searcher else "")
        search_probes = [("SearXNG", SearXNGSearch()), ("DuckDuckGo", DuckDuckGoSearch())]

    print(f"Topic        : {args.topic}")
    print(f"Model        : {args.model}")
    print(f"Search       : {backend_desc}")
    print(f"Snippet FB   : {'OFF (require-fetched)' if args.require_fetched else 'on'}")
    print(f"DB           : {args.db} (before: {db.count_findings()} findings)")
    print(f"Limits       : max_results={args.max_results} max_pages={args.max_pages} "
          f"max_findings={args.max_findings}")
    print("-" * 72)

    for name, backend in search_probes:
        try:
            probe = backend.search(args.topic, max_results=1)
            print(f"[search] {name} OK ({len(probe)} probe result)")
        except SearchBlocked as exc:
            print(f"[search] {name} blocked: {exc}")
        except Exception as exc:  # noqa: BLE001
            print(f"[search] {name} error: {type(exc).__name__}: {exc}")

    # ---- Run the pipeline ---------------------------------------------- #
    pipeline = ResearchPipeline(
        client, db=db, searcher=searcher,
        max_pages=args.max_pages, max_chars=args.max_chars,
        require_fetched=args.require_fetched,
    )
    findings = pipeline.research(
        args.topic, category=args.category,
        max_results=args.max_results, max_pages=args.max_pages,
        save=args.save, max_findings=args.max_findings,
    )

    print("-" * 72)
    verified = sum(1 for f in findings if f.get("verified"))
    print(f"Findings: {len(findings)}  (verified/fetched: {verified}, "
          f"snippet-derived: {len(findings) - verified})")
    for f in findings:
        tag = "VERIFIED " if f.get("verified") else "SNIPPET  "
        print(f"  [{tag}] [{f['category']}] {f['title']}")
        print(f"      price={f['price']}  free_status={f['free_status']}  "
              f"relevance={f['relevance_score']:.1f}")
        print(f"      {f['source_url']}")
    if args.save:
        print(f"DB after save: {db.count_findings()} findings")

    # ---- Source reachability check ------------------------------------- #
    if findings and not args.no_verify:
        print("-" * 72)
        print("Source reachability:")
        for f in findings:
            print(f"  [{check_reachable(f['source_url']):>22s}]  {f['source_url']}")

    # ---- Reports ------------------------------------------------------- #
    if args.reports:
        gen = ReportGenerator(db_path=args.db)
        md = gen.generate_markdown_report()
        html = gen.generate_html_report()
        print("-" * 72)
        print(f"Markdown report: {md}")
        print(f"HTML report    : {html}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
