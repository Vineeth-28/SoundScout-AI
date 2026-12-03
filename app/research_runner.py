#!/usr/bin/env python3
"""Sequential multi-round research runner for SoundScout AI.

Executes research in *rounds*, rotating through the fixed topic list below.
Each round is:

    search (SearXNG only) -> fetch (require-fetched) -> classify/score
    -> deduplicate against the DB -> save -> update live status -> log

Design goals (all required for unattended overnight operation):

* **Live progress in SQLite** - ``research_status`` (singleton) + ``research_runs``
  (one row per round) are updated throughout, so the dashboard can show state
  that survives restarts. No in-memory-only progress.
* **Failure isolation** - a bad round (network, model, timeout) is marked Failed
  and the workflow moves on; it never aborts the whole run.
* **Bounded** - a per-round SIGALRM timeout plus a wall-clock budget check
  between rounds. The cron wrapper adds a hard ``timeout`` backstop too.
* **Single-flight** - an exclusive, non-blocking ``flock`` on
  ``logs/overnight.lock`` prevents overlapping runs (cron AND manual triggers
  share the same lock).
* **Never fabricate** - findings are only saved when the source page was
  actually fetched (``require_fetched=True``); unfetched pages are skipped.

This module is importable (``run_workflow``) and runnable as a script; the
CLI entry point lives in ``scripts/overnight_workflow.py``.
"""

from __future__ import annotations

import datetime as dt
import fcntl
import os
import signal
import sys
import traceback
import uuid
from zoneinfo import ZoneInfo

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from app.ai.openrouter_client import API_KEY_ENV, DEFAULT_MODEL, OpenRouterClient  # noqa: E402
from app.ai.research_pipeline import ResearchPipeline  # noqa: E402
from app.database import SoundScoutDB  # noqa: E402
from app.reports import ReportGenerator  # noqa: E402
from app.research.intelligence import insert_kwargs  # noqa: E402
from app.websearch.searxng import SearXNGSearch  # noqa: E402

IST = ZoneInfo("Asia/Kolkata")
LOG_DIR = os.path.join(PROJECT_ROOT, "logs")
DEFAULT_DB = os.path.join(PROJECT_ROOT, "soundscout.db")
LOCK_PATH = os.path.join(LOG_DIR, "overnight.lock")

# Fixed rotation: (category label, search topic). Exactly the order requested.
ROUND_TOPICS = [
    ("UK Bass", "UK bass sample pack"),
    ("UK Garage", "UK garage sample pack"),
    ("Dubstep", "Dubstep Riddim sample pack 2026"),
    ("UK Bass", "gritty analog bass sample pack"),
    ("Synth Presets", "Serum presets sound design pack"),
    ("Plugins", "VST plugin free deal 2026"),
    ("general", "underground electronic music industry news"),
]

# Safety cap on how long a single round may run (seconds). A round that trips
# this is marked Failed and the workflow continues.
DEFAULT_ROUND_TIMEOUT = 600
# Total wall-clock budget for the whole workflow (seconds). 8h: leaves a full
# hour of slack inside the 00:00-09:00 IST window before the 09:00 report goal.
DEFAULT_TOTAL_BUDGET = 8 * 3600


class RoundTimeout(Exception):
    """Raised when a single round exceeds its SIGALRM budget."""


def _utcnow():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _ist_now():
    return dt.datetime.now(IST)


def _ist_today():
    return _ist_now().date().isoformat()


def load_env_file(path=None):
    """Load KEY=VALUE pairs from ``.env`` into os.environ (no overwrite).

    Returns the number of new keys set. The API key is never printed.
    """
    path = path or os.path.join(PROJECT_ROOT, ".env")
    count = 0
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                key, value = key.strip(), value.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = value
                    count += 1
    except OSError:
        pass
    return count


def next_run_ist(now=None):
    """No scheduled run exists any more.

    Priority 2 removed all automatic/recurring research: a session only ever
    starts from an explicit user action. This is kept for backward
    compatibility and always returns ``None`` so the dashboard shows no
    misleading "next run" time.
    """
    return None


class _Logger:
    """Append-only logger writing to logs/overnight_<IST-date>.log + stdout."""

    def __init__(self, path=None):
        os.makedirs(LOG_DIR, exist_ok=True)
        self.path = path or os.path.join(LOG_DIR, f"overnight_{_ist_today()}.log")
        self._fh = open(self.path, "a", encoding="utf-8")

    def log(self, message):
        line = f"[{_ist_now().strftime('%Y-%m-%d %H:%M:%S IST')}] {message}"
        try:
            print(line, flush=True)
        except Exception:  # noqa: BLE001
            pass
        try:
            self._fh.write(line + "\n")
            self._fh.flush()
        except Exception:  # noqa: BLE001
            pass

    def close(self):
        try:
            self._fh.close()
        except Exception:  # noqa: BLE001
            pass


class _CountingSearcher:
    """Wrap a searcher to count queries and discovered sources."""

    def __init__(self, inner):
        self.inner = inner
        self.queries = []
        self.discovered = 0

    def search(self, query, max_results=5, **kwargs):
        self.queries.append(query)
        results = self.inner.search(query, max_results=max_results, **kwargs)
        self.discovered += len(results or [])
        return results


class _CountingExtractor:
    """Wrap an extractor to count successfully fetched pages + report progress."""

    def __init__(self, inner, on_fetch=None):
        self.inner = inner
        self.fetched = 0
        self._on_fetch = on_fetch

    def fetch_text(self, url):
        text = self.inner.fetch_text(url)
        if text and text.strip():
            self.fetched += 1
        if self._on_fetch:
            try:
                self._on_fetch(self.fetched, url)
            except Exception:  # noqa: BLE001
                pass
        return text


def _normalize_title(title):
    import re
    return re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).strip()


def _dedupe_against_db(db, findings):
    """Drop findings whose source_url or normalised title already exists."""
    existing = db.get_all_findings()
    urls = {f.get("source_url", "") for f in existing}
    titles = {_normalize_title(f.get("title", "")) for f in existing}
    kept = []
    for f in findings:
        url = f.get("source_url", "")
        title = _normalize_title(f.get("title", ""))
        if not url or url in urls or (title and title in titles):
            continue
        urls.add(url)
        titles.add(title)
        kept.append(f)
    return kept


def acquire_lock(path=LOCK_PATH):
    """Take an exclusive non-blocking lock. Returns the file handle or None."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fh = open(path, "w")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        return None
    fh.write(f"pid={os.getpid()} started={_utcnow()}\n")
    fh.flush()
    return fh


def _install_round_alarm(seconds):
    def _handler(signum, frame):  # noqa: ANN001
        raise RoundTimeout(f"round exceeded {seconds}s")
    signal.signal(signal.SIGALRM, _handler)
    signal.alarm(int(seconds))


def _clear_alarm():
    signal.alarm(0)


def run_round(db, client, searcher, extractor, run_id, round_number, total_rounds,
              category, topic, trigger="cron", max_results=12, max_pages=10,
              max_findings=6, round_timeout=DEFAULT_ROUND_TIMEOUT, logger=None,
              dry_run=False):
    """Execute a single research round and persist its progress + counters."""
    log = logger.log if logger else (lambda m: None)
    round_id = db.start_round(run_id, round_number, total_rounds, topic, category,
                              trigger=trigger)
    db.update_status(
        state="Running", run_id=run_id, trigger=trigger, round_number=round_number,
        total_rounds=total_rounds, current_topic=topic, current_category=category,
        phase="searching", progress=f"round {round_number}/{total_rounds}",
        detail=f"searching: {topic}",
        next_run_at=next_run_ist(),
    )
    log(f"round {round_number}/{total_rounds} START  [{category}] {topic}")

    csearcher = _CountingSearcher(searcher)

    def _on_fetch(n, url):
        db.update_status(phase="fetching", detail=f"fetched {n} page(s): {url[:120]}")

    cextractor = _CountingExtractor(extractor, on_fetch=_on_fetch)
    pipeline = ResearchPipeline(
        client, db=db, searcher=csearcher, extractor=cextractor,
        max_pages=max_pages, require_fetched=True,
    )

    result = {
        "round_id": round_id, "round_number": round_number, "topic": topic,
        "category": category, "status": "Failed", "queries": topic,
        "discovered": 0, "fetched": 0, "accepted": 0, "rejected": 0,
        "duplicate": 0, "errors": 0, "inserted": 0, "message": None,
    }

    _install_round_alarm(round_timeout)
    try:
        db.update_status(phase="analyzing", detail=f"classifying pages: {topic}")
        findings = pipeline.research(
            topic, category=category, max_results=max_results,
            max_pages=max_pages, save=False, max_findings=max_findings,
        )
        verified = [f for f in findings if f.get("verified")]
        result["discovered"] = csearcher.discovered
        result["fetched"] = cextractor.fetched

        db.update_status(phase="saving", detail=f"deduplicating {len(verified)} finding(s)")
        fresh = _dedupe_against_db(db, verified)
        result["duplicate"] = len(verified) - len(fresh)
        result["accepted"] = len(verified)
        result["rejected"] = getattr(pipeline, "rejected", 0) + \
            getattr(pipeline, "skipped_unfetched", 0) + len(getattr(pipeline, "errors", []))
        result["errors"] = len(getattr(pipeline, "errors", []))

        inserted = 0
        if not dry_run:
            for f in fresh:
                if db.insert_finding(
                    source_url=f["source_url"], title=f["title"],
                    description=f.get("description", ""), price=f.get("price", ""),
                    free_status=f.get("free_status", "unknown"),
                    relevance_score=f.get("relevance_score", 0.0),
                    category=f.get("category", category), verified=1,
                    **insert_kwargs(f),
                ):
                    inserted += 1
                    log(f"  + saved [{f.get('category')}] {f['title'][:70]}  {f['source_url']}")
        result["inserted"] = inserted
        result["status"] = "Completed"
        result["message"] = (
            f"discovered={result['discovered']} fetched={result['fetched']} "
            f"accepted={result['accepted']} new={inserted} "
            f"dup={result['duplicate']} rejected={result['rejected']}"
        )
        for url, err in getattr(pipeline, "errors", []):
            log(f"  - skipped page: {url} :: {err}")
    except RoundTimeout as exc:
        result["status"] = "Failed"
        result["errors"] += 1
        result["message"] = f"timeout: {exc}"
        log(f"round {round_number} TIMEOUT: {exc}")
    except Exception as exc:  # noqa: BLE001 - one bad round must not kill the run
        result["status"] = "Failed"
        result["errors"] += 1
        result["message"] = f"{type(exc).__name__}: {exc}"
        log(f"round {round_number} ERROR: {type(exc).__name__}: {exc}")
        log(traceback.format_exc())
    finally:
        _clear_alarm()

    db.finish_round(
        round_id, result["status"], queries=result["queries"],
        discovered=result["discovered"], fetched=result["fetched"],
        accepted=result["accepted"], rejected=result["rejected"],
        duplicate=result["duplicate"], errors=result["errors"],
        message=result["message"],
    )
    log(f"round {round_number}/{total_rounds} {result['status']}  {result['message']}")
    return result


def generate_reports(db_path, logger=None, day=None):
    """Generate the daily Markdown + HTML reports. Returns (md, html) paths."""
    log = logger.log if logger else (lambda m: None)
    day = day or _ist_today()
    gen = ReportGenerator(db_path=db_path)
    md = gen.generate_markdown_report(filename=f"soundscout_daily_{day}.md")
    html = gen.generate_html_report(filename=f"soundscout_daily_{day}.html")
    log(f"reports written: {md}")
    log(f"reports written: {html}")
    return md, html


def run_workflow(db_path=None, rounds=None, cycles=1, trigger="cron",
                 max_results=12, max_pages=10, max_findings=6,
                 round_timeout=DEFAULT_ROUND_TIMEOUT,
                 total_budget=DEFAULT_TOTAL_BUDGET, model=None,
                 run_id=None, dry_run=False, generate_reports_flag=True,
                 logger=None):
    """Run the multi-round overnight workflow.

    ``rounds`` selects how many topics from :data:`ROUND_TOPICS` to run per
    cycle (default: the full 7). ``cycles`` repeats the rotation until the
    budget runs out or the cycle count is reached. Returns a summary dict.
    """
    db_path = db_path or DEFAULT_DB
    log = logger.log if logger else _Logger().log
    load_env_file()

    run_id = run_id or uuid.uuid4().hex[:12]
    if rounds is None:
        selected = list(ROUND_TOPICS)
    elif rounds <= 0:
        selected = []
    else:
        selected = ROUND_TOPICS[:rounds]
    total_rounds = len(selected) * max(1, int(cycles))

    db = SoundScoutDB(db_path)
    started = _ist_now()
    summary = {
        "run_id": run_id, "trigger": trigger, "started_at": started.isoformat(),
        "total_rounds": total_rounds, "rounds_run": 0, "completed": 0,
        "failed": 0, "new_findings": 0, "state": "Failed", "reports": [],
        "errors": [],
    }

    if not os.environ.get(API_KEY_ENV):
        msg = f"{API_KEY_ENV} is not set; cannot run research."
        log(f"FATAL: {msg}")
        db.update_status(state="Failed", last_error=msg, phase="finished",
                         progress="failed", last_run_state="Failed",
                         last_run_finished_at=_utcnow(), next_run_at=next_run_ist())
        summary["errors"].append(msg)
        return summary

    client = OpenRouterClient(model=model or os.environ.get("OPENROUTER_MODEL", DEFAULT_MODEL))
    searcher = SearXNGSearch()          # SearXNG only, per requirement
    from app.websearch.extract import PageExtractor
    extractor = PageExtractor()

    db.start_run(run_id, trigger=trigger, total_rounds=total_rounds)
    db.update_status(next_run_at=next_run_ist())
    log("=" * 68)
    log(f"WORKFLOW start run_id={run_id} trigger={trigger} "
        f"rounds={total_rounds} budget={total_budget}s model={client.model}")

    deadline = started + dt.timedelta(seconds=total_budget)
    round_number = 0
    try:
        for cycle in range(max(1, int(cycles))):
            if _ist_now() >= deadline:
                log("total budget reached; stopping before next cycle")
                break
            for category, topic in selected:
                if _ist_now() >= deadline:
                    log("total budget reached; stopping")
                    break
                round_number += 1
                r = run_round(
                    db, client, searcher, extractor, run_id, round_number,
                    total_rounds, category, topic, trigger=trigger,
                    max_results=max_results, max_pages=max_pages,
                    max_findings=max_findings, round_timeout=round_timeout,
                    logger=logger, dry_run=dry_run,
                )
                summary["rounds_run"] += 1
                summary["new_findings"] += r["inserted"]
                if r["status"] == "Completed":
                    summary["completed"] += 1
                else:
                    summary["failed"] += 1
                    summary["errors"].append(f"round {round_number}: {r['message']}")
                    db.update_status(last_error=f"round {round_number}: {r['message']}")

        # ---- final reports ------------------------------------------------ #
        if generate_reports_flag:
            db.update_status(phase="reports", detail="generating daily reports")
            try:
                md, html = generate_reports(db_path, logger=logger)
                summary["reports"] = [md, html]
            except Exception as exc:  # noqa: BLE001
                log(f"report generation failed: {type(exc).__name__}: {exc}")
                summary["errors"].append(f"reports: {exc}")

        state = "Completed" if summary["failed"] == 0 else "Completed"
        # A run is Completed even with some failed rounds (workflow finished);
        # Failed is reserved for a run that produced no usable rounds at all.
        if summary["completed"] == 0:
            state = "Failed"
        summary["state"] = state
        last_err = summary["errors"][-1] if summary["errors"] else None
        if summary["rounds_run"] == 0:
            # A no-op run (e.g. --rounds 0): reset state, leave last-success alone.
            db.update_status(state="Idle", phase="finished", progress="done",
                             run_id=None, round_number=0, total_rounds=0,
                             current_topic=None, current_category=None,
                             next_run_at=next_run_ist())
        else:
            db.finish_run(state=state, error=last_err)
        db.update_status(next_run_at=next_run_ist())
        log(f"WORKFLOW finished state={state} rounds={summary['rounds_run']} "
            f"completed={summary['completed']} failed={summary['failed']} "
            f"new_findings={summary['new_findings']}")
    except Exception as exc:  # noqa: BLE001 - catastrophic failure
        log(f"WORKFLOW FATAL: {type(exc).__name__}: {exc}")
        log(traceback.format_exc())
        summary["errors"].append(f"fatal: {exc}")
        summary["state"] = "Failed"
        db.finish_run(state="Failed", error=str(exc))
        db.update_status(next_run_at=next_run_ist())

    return summary
