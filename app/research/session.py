"""A finite, controlled, stop-aware research session.

A session runs a bounded number of rounds (default 3) or until a wall-clock
duration limit (default 15 minutes) is reached - whichever comes first - and
then stops. It never reschedules itself and never starts on its own; it only
runs when a caller explicitly invokes :meth:`ResearchSession.run`.

Each round:

    select target -> search -> fetch/extract -> AI classify -> validate
    -> deduplicate -> persist new findings -> update progress

Stopping: :meth:`app.database.SoundScoutDB.request_stop` sets a flag the
session polls between page fetches (via a stop-aware extractor) and between
rounds, so a stop is prompt and clean. A stopped round is not persisted.
"""

from __future__ import annotations

import datetime as dt
import time as _time
import uuid
from typing import Any, Callable, Dict, List, Optional, Sequence
from zoneinfo import ZoneInfo

from app.ai.research_pipeline import ResearchPipeline
from app.research.budget import BudgetExceededError, WeeklyBudget
from app.research.dedupe import dedupe_against_db
from app.research.errors import SessionStopped
from app.research.intelligence import insert_kwargs
from app.research.topics import build_targets, load_topic_config
from app.research_runner import (
    RoundTimeout,
    _CountingExtractor,
    _CountingSearcher,
    _clear_alarm,
    _install_round_alarm,
)

IST = ZoneInfo("Asia/Kolkata")

DEFAULT_ROUNDS = 3
DEFAULT_DURATION_SECONDS = 15 * 60
DEFAULT_ROUND_TIMEOUT = 600
DEFAULT_MAX_RESULTS = 12
DEFAULT_MAX_PAGES = 8
DEFAULT_MAX_FINDINGS = 5


def _ist_now() -> dt.datetime:
    return dt.datetime.now(IST)


class _StoppableExtractor:
    """Wrap an extractor and abort the fetch loop when a stop is requested."""

    def __init__(self, inner, should_stop: Callable[[], bool]) -> None:
        self.inner = inner
        self._should_stop = should_stop

    def fetch_text(self, url: str) -> str:
        if self._should_stop():
            raise SessionStopped("stop requested")
        return self.inner.fetch_text(url)


class ResearchSession:
    """Execute one bounded research session against a SoundScout database."""

    def __init__(
        self,
        db,
        client,
        searcher,
        extractor,
        *,
        rounds: int = DEFAULT_ROUNDS,
        duration: float = DEFAULT_DURATION_SECONDS,
        categories: Optional[Sequence[str]] = None,
        max_results: int = DEFAULT_MAX_RESULTS,
        max_pages: int = DEFAULT_MAX_PAGES,
        max_findings: int = DEFAULT_MAX_FINDINGS,
        round_timeout: float = DEFAULT_ROUND_TIMEOUT,
        trigger: str = "manual",
        logger=None,
        dry_run: bool = False,
        config: Optional[dict] = None,
        clock: Optional[Callable[[], float]] = None,
        now: Optional[Callable[[], dt.datetime]] = None,
        budget: Optional[WeeklyBudget] = None,
    ) -> None:
        self.db = db
        self.client = client
        self.searcher = searcher
        self.extractor = extractor
        self.rounds = int(rounds) if isinstance(rounds, int) and rounds > 0 else DEFAULT_ROUNDS
        self.duration = float(duration) if duration and duration > 0 else DEFAULT_DURATION_SECONDS
        self.categories = list(categories or [])
        self.max_results = int(max_results)
        self.max_pages = int(max_pages)
        self.max_findings = int(max_findings)
        self.round_timeout = float(round_timeout)
        self.trigger = trigger
        self.logger = logger
        self.dry_run = dry_run
        self.config = config or load_topic_config()
        self._clock = clock or _time.monotonic
        self._now = now or _ist_now
        # Optional weekly API budget guard. When present the client refuses any
        # call once the cap is reached, so a session can never overspend.
        self.budget = budget
        self._install_budget_guard()

    def _install_budget_guard(self) -> None:
        if self.budget is None:
            return
        try:
            self.budget.reset_if_new_week()
            self.client.guard = lambda: not self.budget.exhausted()
        except Exception:  # noqa: BLE001 - a budget guard must never crash startup
            pass

    def _record_round_budget(self, before: Dict[str, int]) -> float:
        """Persist the API spend accrued during one round. Returns USD cost."""
        if self.budget is None:
            return 0.0
        after = getattr(self.client, "usage", {}) or {}
        dpt = int(after.get("prompt_tokens", 0)) - int(before.get("prompt_tokens", 0))
        dct = int(after.get("completion_tokens", 0)) - int(before.get("completion_tokens", 0))
        dcalls = int(after.get("calls", 0)) - int(before.get("calls", 0))
        if dpt <= 0 and dct <= 0 and dcalls <= 0:
            return 0.0
        cost = self.budget.record(
            prompt_tokens=max(0, dpt), completion_tokens=max(0, dct),
            model=getattr(self.client, "model", None), calls=max(1, dcalls),
        )
        return cost

    # ------------------------------------------------------------------ #
    def _log(self, message: str) -> None:
        if self.logger is not None:
            self.logger.log(message)

    def _stop_requested(self) -> bool:
        try:
            return bool(self.db.get_status().get("stop_requested"))
        except Exception:  # noqa: BLE001 - never let a status read abort a run
            return False

    def build_targets(self):
        """The ordered, finite list of targets this session will research."""
        return build_targets(self.categories, self.rounds, self.config)

    # ------------------------------------------------------------------ #
    def run(self) -> Dict[str, Any]:
        """Run the session to completion, a stop, or the time limit."""
        targets = self.build_targets()
        run_id = uuid.uuid4().hex[:12]
        summary: Dict[str, Any] = {
            "run_id": run_id, "trigger": self.trigger, "state": "Failed",
            "rounds": len(targets), "rounds_run": 0, "new_findings": 0,
            "duplicate": 0, "rejected": 0, "errors": 0,
            "time_limit_reached": False, "stopped": False,
            "api_cost_usd": 0.0, "budget_exhausted": False,
            "started_at": self._now().isoformat(),
            "targets": [t.as_dict() for t in targets],
        }

        # A new session always starts clean (no stale stop signal).
        self.db.clear_stop_request()

        if not targets:
            self.db.update_status(
                state="Idle", phase="finished", progress="idle",
                round_number=0, total_rounds=0, current_topic=None,
                current_category=None, detail="no topics selected",
                stop_requested=0, next_run_at=None,
            )
            summary["state"] = "Idle"
            self._log("SESSION no targets selected; nothing to do")
            return summary

        self.db.set_session_limits(rounds_limit=self.rounds, duration_limit=int(self.duration))
        self.db.start_run(run_id, trigger=self.trigger, total_rounds=len(targets))
        self.db.update_status(rounds_limit=self.rounds, duration_limit=int(self.duration))
        self._log(
            f"SESSION start run_id={run_id} rounds={len(targets)} "
            f"duration={int(self.duration)}s categories={self.categories or 'default'}"
        )

        deadline = self._clock() + self.duration
        state = "Completed"
        fatal: Optional[str] = None
        try:
            for index, target in enumerate(targets, 1):
                if self._stop_requested():
                    state, summary["stopped"] = "Stopped", True
                    self._log("stop requested before next round; ending session")
                    break
                if self.budget is not None and self.budget.exhausted():
                    state, summary["stopped"] = "Stopped", True
                    summary["budget_exhausted"] = True
                    self._log("weekly API budget exhausted; ending session")
                    break
                if self._clock() >= deadline:
                    summary["time_limit_reached"] = True
                    self._log("time limit reached; ending session")
                    break

                before_usage = dict(getattr(self.client, "usage", {}) or {})
                result = self._run_round(run_id, index, len(targets), target)
                spent = self._record_round_budget(before_usage)
                if spent:
                    summary["api_cost_usd"] = round(summary.get("api_cost_usd", 0.0) + spent, 8)
                    self._log(f"round {index} API cost ${spent:.6f}; {self.budget.summary_line()}")
                summary["rounds_run"] += 1
                summary["new_findings"] += result["inserted"]
                summary["duplicate"] += result["duplicate"]
                summary["rejected"] += result["rejected"]
                summary["errors"] += result["errors"]
                self.db.update_status(round_number=index)
                if result["status"] == "Stopped":
                    state, summary["stopped"] = "Stopped", True
                    if result.get("message") == "weekly budget reached":
                        summary["budget_exhausted"] = True
                    break
        except Exception as exc:  # noqa: BLE001 - catastrophic failure only
            state = "Failed"
            fatal = f"{type(exc).__name__}: {exc}"
            self._log(f"SESSION FATAL: {fatal}")

        # ---- finalise ---------------------------------------------------- #
        self.db.finish_run(state=state, error=fatal)
        detail = "stopped by user" if state == "Stopped" else (
            "time limit reached" if summary["time_limit_reached"] else "done"
        )
        self.db.update_status(
            state=state, phase="finished", progress="done",
            current_topic=None, current_category=None, detail=detail,
            stop_requested=0, next_run_at=None,
        )
        self._log(
            f"SESSION finished state={state} rounds_run={summary['rounds_run']} "
            f"new_findings={summary['new_findings']} duplicates={summary['duplicate']} "
            f"errors={summary['errors']}"
        )
        if self.budget is not None:
            summary["budget"] = self.budget.summary()
            self._log(self.budget.summary_line())
        summary["state"] = state
        return summary

    # ------------------------------------------------------------------ #
    def _run_round(self, run_id, round_number, total_rounds, target) -> Dict[str, Any]:
        """Execute one round; always returns a result dict (never raises)."""
        db = self.db
        round_id = db.start_round(
            run_id, round_number, total_rounds, target.query, target.category,
            trigger=self.trigger,
        )
        db.update_status(
            state="Running", run_id=run_id, trigger=self.trigger,
            round_number=round_number, total_rounds=total_rounds,
            current_topic=target.query, current_category=target.category,
            phase="searching", progress=f"round {round_number}/{total_rounds}",
            detail=f"searching: {target.query}",
        )
        self._log(f"round {round_number}/{total_rounds} START [{target.category}] {target.query}")

        csearcher = _CountingSearcher(self.searcher)

        def _on_fetch(n, url):  # noqa: ANN001
            db.update_status(phase="fetching", detail=f"fetched {n} page(s): {url[:120]}")

        cextractor = _CountingExtractor(self.extractor, on_fetch=_on_fetch)
        stoppable = _StoppableExtractor(cextractor, self._stop_requested)
        pipeline = ResearchPipeline(
            self.client, db=db, searcher=csearcher, extractor=stoppable,
            max_pages=self.max_pages, require_fetched=True, target=target,
        )

        result: Dict[str, Any] = {
            "round_id": round_id, "round_number": round_number, "topic": target.query,
            "category": target.category, "status": "Failed", "discovered": 0,
            "fetched": 0, "accepted": 0, "rejected": 0, "duplicate": 0,
            "errors": 0, "inserted": 0, "message": None,
        }

        alarm_armed = True
        try:
            _install_round_alarm(self.round_timeout)
        except (ValueError, OSError):
            alarm_armed = False  # not the main thread; rely on the session deadline

        try:
            db.update_status(phase="analyzing", detail=f"classifying pages: {target.query}")
            findings = pipeline.research(
                target.query, category=target.category, max_results=self.max_results,
                max_pages=self.max_pages, save=False, max_findings=self.max_findings,
            )
            verified = [f for f in findings if f.get("verified")]
            result["discovered"] = csearcher.discovered
            result["fetched"] = cextractor.fetched
            result["accepted"] = len(verified)
            result["rejected"] = (
                getattr(pipeline, "rejected", 0)
                + getattr(pipeline, "skipped_unfetched", 0)
                + getattr(pipeline, "skipped_invalid", 0)
                + len(getattr(pipeline, "errors", []))
            )
            result["errors"] = len(getattr(pipeline, "errors", []))

            db.update_status(phase="saving", detail=f"deduplicating {len(verified)} finding(s)")
            fresh, duplicates = dedupe_against_db(db, verified)
            result["duplicate"] = duplicates

            inserted = 0
            if not self.dry_run:
                for f in fresh:
                    if db.insert_finding(
                        source_url=f["source_url"], title=f["title"],
                        description=f.get("description", ""), price=f.get("price", ""),
                        free_status=f.get("free_status", "unknown"),
                        relevance_score=f.get("relevance_score", 0.0),
                        category=f.get("category", target.category), verified=1,
                        **insert_kwargs(f),
                    ):
                        inserted += 1
                        self._log(
                            f"  + saved [{f.get('category')}] "
                            f"{f['title'][:70]}  {f['source_url']}"
                        )
            result["inserted"] = inserted
            result["status"] = "Completed"
            result["message"] = (
                f"discovered={result['discovered']} fetched={result['fetched']} "
                f"accepted={result['accepted']} new={inserted} "
                f"dup={result['duplicate']} rejected={result['rejected']}"
            )
            for url, err in getattr(pipeline, "errors", []):
                self._log(f"  - skipped page: {url} :: {err}")
        except BudgetExceededError:
            result["status"] = "Stopped"
            result["message"] = "weekly budget reached"
            self._log(f"round {round_number} STOPPED: weekly API budget reached")
        except SessionStopped:
            result["status"] = "Stopped"
            result["message"] = "stopped by user"
            self._log(f"round {round_number} STOPPED by user")
        except RoundTimeout as exc:
            result["status"] = "Failed"
            result["errors"] += 1
            result["message"] = f"timeout: {exc}"
            self._log(f"round {round_number} TIMEOUT: {exc}")
        except Exception as exc:  # noqa: BLE001 - one bad round must not kill the session
            result["status"] = "Failed"
            result["errors"] += 1
            result["message"] = f"{type(exc).__name__}: {exc}"
            self._log(f"round {round_number} ERROR: {result['message']}")
        finally:
            if alarm_armed:
                _clear_alarm()

        db.finish_round(
            round_id, result["status"], queries=result["topic"],
            discovered=result["discovered"], fetched=result["fetched"],
            accepted=result["accepted"], rejected=result["rejected"],
            duplicate=result["duplicate"], errors=result["errors"],
            message=result["message"],
        )
        self._log(f"round {round_number}/{total_rounds} {result['status']}  {result['message']}")
        return result
