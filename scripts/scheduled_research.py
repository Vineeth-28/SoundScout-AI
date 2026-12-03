#!/usr/bin/env python3
"""Scheduled overnight research + daily report + notification (Priority 4).

Runs ONE bounded research session — the same single-flight path the dashboard
uses — then builds the daily report and (optionally) notifies. Intended to be
invoked by the ``soundscout-research`` systemd timer at midnight IST.

Guarantees:

* **Bounded** — the session is finite (rounds + duration) and this wrapper never
  loops forever and never reschedules itself.
* **Retry with a hard limit** — on failure the session is retried at most
  ``--retries`` times (default 2) with a short backoff, and never past the
  deadline.
* **No overlap** — the session holds the flock, so two runs can never overlap;
  a locked run exits immediately without retrying.
* **Failure logging** — every attempt is logged to ``logs/schedule_<IST date>.log``.
* **Safe notifications** — a failed notification can never abort the run.
* **Deadline** — the run stops trying after 09:00 IST (or ``--max-minutes`` when
  started after 09:00), matching "finish by 9 AM IST".

Exit codes: 0 ok, 1 research failed after retries, 2 config error (no API key),
3 another session holds the lock, 4 deadline exceeded before starting.
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import subprocess
import sys
import time
from zoneinfo import ZoneInfo

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

from app import research_runner as rr  # noqa: E402
from app.ai.openrouter_client import API_KEY_ENV  # noqa: E402
from app.database import SoundScoutDB  # noqa: E402
from app.notify import Notifier  # noqa: E402
from app.reports import ReportGenerator  # noqa: E402
from app.research.budget import WeeklyBudget  # noqa: E402

IST = ZoneInfo("Asia/Kolkata")
SESSION_SCRIPT = os.path.join(PROJECT_ROOT, "scripts", "research_session.py")
VENV_PY = os.path.join(PROJECT_ROOT, ".venv", "bin", "python")
DEFAULT_DB = os.path.join(PROJECT_ROOT, "soundscout.db")
LOG_DIR = os.path.join(PROJECT_ROOT, "logs")

# Per-weekday plan. Saturday gets the single 1-hour session that REPLACES the
# regular 15-minute session (never both). Every other day runs 15 minutes.
WEEKDAY_ROUNDS = 3
WEEKDAY_MINUTES = 15
SATURDAY_ROUNDS = 6
SATURDAY_MINUTES = 60

_LOG_FH = None


def log(message):
    stamp = dt.datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S IST")
    line = f"[{stamp}] {message}"
    print(line, flush=True)
    if _LOG_FH is not None:
        _LOG_FH.write(line + "\n")
        _LOG_FH.flush()


def _deadline(start):
    today_9 = start.replace(hour=9, minute=0, second=0, microsecond=0)
    return today_9 if today_9 > start else None


def _scheduled_plan(args, now=None):
    """Resolve (rounds, duration_minutes, is_saturday) for today's scheduled run.

    Saturday runs the single 1-hour session that replaces the 15-minute one.
    An explicit ``--rounds`` / ``--duration-minutes`` always wins.
    """
    now = now or dt.datetime.now(IST)
    is_saturday = now.weekday() == 5  # Monday=0 ... Sunday=6
    rounds = args.rounds if args.rounds is not None else (
        SATURDAY_ROUNDS if is_saturday else WEEKDAY_ROUNDS)
    minutes = args.duration_minutes if args.duration_minutes is not None else (
        SATURDAY_MINUTES if is_saturday else WEEKDAY_MINUTES)
    return rounds, minutes, is_saturday


def _run_session(args, attempt, rounds, minutes):
    """Run one bounded session subprocess; return its exit code."""
    cmd = [VENV_PY, SESSION_SCRIPT, "--trigger", "cron",
           "--rounds", str(rounds),
           "--duration-minutes", str(minutes),
           "--max-results", str(args.max_results),
           "--max-pages", str(args.max_pages),
           "--max-findings", str(args.max_findings)]
    if args.categories:
        cmd += ["--categories", args.categories]
    if args.dry_run:
        cmd += ["--dry-run"]
    if args.db:
        cmd += ["--db", args.db]
    log(f"attempt {attempt}: {' '.join(cmd)}")
    proc = subprocess.run(cmd, cwd=PROJECT_ROOT, env=os.environ.copy())
    return proc.returncode


def _ranked_findings(db, start, end, top_n):
    """Return ``(all_findings, top_n)`` for the UTC text range, ranked best-first.

    Ranking uses the deterministic quality score first, then relevance — both are
    evidence-based (never model-fabricated), so the "best discoveries" summary is
    reproducible and does not invent anything.
    """
    findings = db.get_findings_between(start, end)

    def _score(f):
        return (f.get("quality_score") or 0, f.get("relevance_score") or 0)

    return findings, sorted(findings, key=_score, reverse=True)[:top_n]


def _best_discoveries_text(ranked):
    """Format the top findings as a Telegram-friendly block.

    Each entry shows: title, free/paid + price, genre, category, relevance and
    quality score, and the direct source link — exactly what the daily/weekly
    digests are required to include.
    """
    if not ranked:
        return "No new findings in this period."
    lines = []
    for i, f in enumerate(ranked, 1):
        title = f.get("title") or "(untitled)"
        free = f.get("free_status") or "unknown"
        price = f.get("price") or "N/A"
        genre = f.get("genre") or ""
        category = f.get("category") or ""
        rel = f.get("relevance_score")
        qual = f.get("quality_score")
        meta = [f"{free} · {price}"]
        if genre:
            meta.append("genre: " + str(genre))
        if category and category != genre:
            meta.append("category: " + str(category))
        scores = []
        try:
            if rel:
                scores.append("rel {:.1f}".format(float(rel)))
        except (TypeError, ValueError):
            pass
        try:
            if qual:
                scores.append("quality {:.1f}".format(float(qual)))
        except (TypeError, ValueError):
            pass
        if scores:
            meta.append(", ".join(scores))
        lines.append(f"{i}. {title}")
        lines.append("   " + " | ".join(meta))
        url = f.get("source_url") or ""
        if url:
            lines.append("   " + url)
    return "\n".join(lines)


def _report_notifier():
    """Notifier restricted to Telegram for reports (email is never used).

    Report digests must go to Telegram only. We pass a copy of the environment
    with any SMTP/email variables removed, so even if email is configured for
    other uses it can never carry a report.
    """
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("SOUNDSCOUT_SMTP") and not k.startswith("SOUNDSCOUT_EMAIL")}
    return Notifier(env=env)


def _trends_digest_text(db, top_n=10):
    """Build the 'Sample Pack & Sound Trends' section for the weekly digest.

    Uses only stored official-chart snapshots. Never invents a ranking: with no
    snapshot it says so plainly. Genre spotlights are labelled as keyword matches.
    """
    latest = db.get_latest_trends("splice", "packs")
    if not latest.get("available"):
        return ("Sample Pack & Sound Trends: no verified Splice chart data "
                "captured this week.")
    date = latest.get("snapshot_date")
    rows = latest.get("rows", [])[:top_n]
    lines = [f"Sample Pack & Sound Trends (Splice official chart, snapshot {date}):",
             "Top trending packs:"]
    arrows = {"up": "↑", "down": "↓", "same": "→"}
    for r in rows:
        cre = f" — {r['creator']}" if r.get("creator") else ""
        samp = f" · {r['samples']} samples" if r.get("samples") else ""
        arrow = arrows.get(r.get("direction"), "–")
        move = f"{arrow}{r.get('delta') or ''}" if r.get("direction") in ("up", "down") else arrow
        lines.append(f"{r['rank']}. {r['name']}{cre}{samp}  {move} (score {r.get('score')})")
        if r.get("url"):
            lines.append(f"   {r['url']}")
    try:
        from app.trends.splice import spotlight
        spot = spotlight(latest.get("rows", []))
        if spot:
            lines.append("Genre spotlight (keyword-matched from the official chart, "
                         "not an official per-genre chart):")
            for genre, rs in spot.items():
                lines.append(f"  {genre}: " + ", ".join(x["name"] for x in rs[:3]))
    except Exception:  # noqa: BLE001
        pass
    return "\n".join(lines)


def _packs_digest_text(db, days=7, top_n=8):
    """'Sample packs discovered this week' section for the weekly digest.

    Ranks legitimate sound-library findings from the last ``days`` IST days by
    the evidence-based quality score, then relevance. Includes price/free status,
    both scores, and the direct source link.
    """
    try:
        from app.database import SOUND_LIBRARY_CATEGORIES
    except Exception:  # noqa: BLE001
        SOUND_LIBRARY_CATEGORIES = ()
    end = dt.datetime.now(IST)
    start = end - dt.timedelta(days=days)

    def _utc(d):
        return d.astimezone(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    try:
        rows = db.get_findings_between(_utc(start), _utc(end))
    except Exception:  # noqa: BLE001
        rows = []
    packs = [f for f in rows
             if (f.get("category") or "") in SOUND_LIBRARY_CATEGORIES
             or f.get("sample_count")]

    def _score(f):
        return (f.get("quality_score") or 0, f.get("relevance_score") or 0)

    packs.sort(key=_score, reverse=True)
    packs = packs[:top_n]
    if not packs:
        return "Sample packs discovered this week: none yet."
    lines = ["Sample packs discovered this week:"]
    for f in packs:
        meta = []
        if f.get("category"):
            meta.append(str(f["category"]))
        if f.get("free_status"):
            meta.append(str(f["free_status"]))
        if f.get("price"):
            meta.append(str(f["price"]))
        scores = []
        try:
            if f.get("relevance_score"):
                scores.append("rel {:.1f}".format(float(f["relevance_score"])))
        except (TypeError, ValueError):
            pass
        try:
            if f.get("quality_score"):
                scores.append("qual {:.1f}".format(float(f["quality_score"])))
        except (TypeError, ValueError):
            pass
        tail = (" | " + ", ".join(scores)) if scores else ""
        lines.append(f"- {f.get('title', '')} — " + " · ".join(meta) + tail)
        if f.get("source_url"):
            lines.append(f"   {f['source_url']}")
    return "\n".join(lines)


def _radar_digest_text(db, top_n=5, compact=False):
    """'Plugin & Max for Live Radar' section for the daily/weekly digest.

    Only items discovered from official/authorised sources appear here -- the
    radar blocks piracy/warez domains at ingestion, so nothing in this list can
    be a warez listing. Fields absent from a source stay absent (never invented).
    """
    if compact:
        top_n = min(top_n, 3)
    lines = ["Plugin & Max for Live Radar:"]
    sections = [
        ("New plugins", dict(kind="plugin", sort="newest")),
        ("Plugin updates", dict(kind="plugin", status="update", sort="newest")),
        ("Upcoming plugins", dict(kind="plugin", status="upcoming", sort="newest")),
        ("Official plugin discounts", dict(kind="plugin", status="discount", sort="relevance")),
        ("Free plugins", dict(kind="plugin", free_status="free", sort="relevance")),
        ("Most relevant for bass music", dict(sort="relevance")),
        ("New Max for Live devices", dict(kind="m4l", sort="newest")),
        ("Free Max for Live devices", dict(kind="m4l", free_status="free", sort="relevance")),
    ]
    if compact:
        sections = [sections[0], sections[1], sections[4], sections[6], sections[7]]
    any_items = False
    for label, kwargs in sections:
        try:
            items = db.get_radar_items(limit=top_n, **kwargs)
        except Exception:  # noqa: BLE001
            items = []
        if not items:
            continue
        any_items = True
        lines.append(f"\n{label}:")
        for it in items:
            meta = []
            if it.get("category"):
                meta.append(str(it["category"]))
            if it.get("free_status") and it["free_status"] != "unknown":
                meta.append(str(it["free_status"]))
            if it.get("genre"):
                meta.append(str(it["genre"]))
            try:
                if it.get("relevance_score"):
                    meta.append("rel {:.1f}".format(float(it["relevance_score"])))
            except (TypeError, ValueError):
                pass
            desc = (it.get("description") or "").strip()
            if len(desc) > 110:
                desc = desc[:107] + "..."
            lines.append("- {} ({})".format(it.get("name") or "?", ", ".join(meta) or "—"))
            if desc:
                lines.append(f"  {desc}")
            if it.get("official_url"):
                lines.append(f"  {it['official_url']}")
    # Watchlist alerts: watched items that got a new version/new status.
    try:
        watched_updates = db.radar_watchlist_updates(limit=top_n)
    except Exception:  # noqa: BLE001
        watched_updates = []
    if watched_updates:
        any_items = True
        lines.append("\nWatchlist updates:")
        for it in watched_updates:
            ver = ("v" + it["version"]) if it.get("version") else "new version"
            lines.append("- {} ({})".format(it.get("name") or "?", ver))
            if it.get("official_url"):
                lines.append(f"  {it['official_url']}")
    if not any_items:
        return ("Plugin & Max for Live Radar: nothing new yet — the radar fills in "
                "from official sources on the next run.")
    return "\n".join(lines)


def _refresh_radar(db, log_fn, max_results=5, max_pages=15):
    """Best-effort radar discovery on the EXISTING schedule (no new timers).

    SearXNG + page extraction only, so this adds NO API spend. Never raises.
    Set SOUNDSCOUT_RADAR_DISABLE=1 to skip it entirely (tests, or to pause the
    radar without touching the schedules).
    """
    if os.environ.get("SOUNDSCOUT_RADAR_DISABLE"):
        log_fn("radar refresh disabled (SOUNDSCOUT_RADAR_DISABLE)")
        return None
    try:
        from app.radar.discover import RadarDiscovery
        counts = RadarDiscovery(db, log=log_fn, fetch_delay=0.2).run(
            kind="all", max_results=max_results, max_pages=max_pages)
        log_fn(f"radar refresh: {counts}")
        return counts
    except Exception as exc:  # noqa: BLE001
        log_fn(f"radar refresh skipped: {type(exc).__name__}: {exc}")
        return None


def _refresh_trends(db, log_fn):
    """Best-effort: fetch official Splice charts and store today's snapshot."""
    try:
        from app.trends.splice import collect
        data = collect()
        today = dt.datetime.now(IST).strftime("%Y-%m-%d")
        for chart, rows in (data or {}).items():
            n = db.save_trend_snapshot(rows, source="splice", chart=chart,
                                       snapshot_date=today)
            log_fn(f"trends: {chart} snapshot {today} ({n} rows)")
        if not data:
            log_fn("trends: no verified chart data captured")
    except Exception as exc:  # noqa: BLE001 - trends must never break the report
        log_fn(f"trends fetch skipped: {type(exc).__name__}: {exc}")


def run_weekly(args):
    """Generate + notify the weekly report only (no research session)."""
    start = dt.datetime.now(IST)
    log("=" * 68)
    log(f"Weekly report start ({start.strftime('%Y-%m-%d %H:%M:%S IST')})")
    rr.load_env_file()
    db = SoundScoutDB(args.db or DEFAULT_DB)

    # Refresh official Splice trends so the digest carries this week's data.
    _refresh_trends(db, log)
    # Refresh the plugin / M4L radar (official sources only, no API budget).
    _refresh_radar(db, log)

    report_paths = None
    try:
        gen = ReportGenerator(db_path=args.db or DEFAULT_DB)
        md_path, html_path = gen.generate_weekly_report()
        report_paths = (md_path, html_path)
        log(f"weekly report: {md_path} | {html_path}")
    except Exception as exc:  # noqa: BLE001
        log(f"weekly report generation FAILED: {type(exc).__name__}: {exc}")
        if args.notify:
            try:
                _report_notifier().send("SoundScout AI: weekly report FAILED",
                                        f"Weekly report generation failed: {type(exc).__name__}")
            except Exception as exc2:  # noqa: BLE001
                log(f"notification error: {exc2}")
        return 1

    if args.notify:
        try:
            end_day = dt.datetime.now(IST).strftime("%Y-%m-%d")
            start_day = (dt.datetime.now(IST) - dt.timedelta(days=6)).strftime("%Y-%m-%d")
            s, _ = ReportGenerator()._ist_day_bounds(start_day)
            _, e = ReportGenerator()._ist_day_bounds(end_day)
            findings, ranked = _ranked_findings(db, s, e, args.summary_top_n)
            free = sum(1 for f in findings
                       if (f.get("free_status") or "").lower() == "free")
            subject = f"SoundScout AI: weekly report ({start_day} → {end_day})"
            body = (f"{len(findings)} findings over 7 days ({free} free).\n\n"
                    f"Best discoveries:\n{_best_discoveries_text(ranked)}\n\n"
                    f"{_packs_digest_text(db)}\n\n"
                    f"{_trends_digest_text(db)}\n\n"
                    f"{_radar_digest_text(db)}\n\n"
                    f"{WeeklyBudget().summary_line()}\n"
                    + (f"\nReport: {report_paths[0]}\n" if report_paths else ""))
            _report_notifier().send(subject, body)
        except Exception as exc:  # noqa: BLE001
            log(f"notification error: {exc}")

    log("weekly run finished OK")
    return 0


def run(args):
    if getattr(args, "weekly", False):
        return run_weekly(args)
    start = dt.datetime.now(IST)
    log("=" * 68)
    log(f"Scheduled research start ({start.strftime('%Y-%m-%d %H:%M:%S IST')})")

    rr.load_env_file()
    if not os.environ.get(API_KEY_ENV):
        log(f"FATAL: {API_KEY_ENV} is not set; cannot run research.")
        if args.notify:
            Notifier().send("SoundScout AI: research NOT run",
                            "Missing OPENROUTER_API_KEY; overnight research did not run.")
        return 2

    deadline = _deadline(start)
    if args.ignore_deadline or deadline is None:
        deadline = start + dt.timedelta(minutes=args.max_minutes)
    log(f"deadline: {deadline.strftime('%Y-%m-%d %H:%M IST')}")

    rounds, minutes, is_saturday = _scheduled_plan(args)
    log(f"plan: {'Saturday' if is_saturday else 'weekday'} session — "
        f"rounds={rounds} duration={minutes} min")

    # ---- weekly budget hard-stop (pre-flight) -------------------------- #
    budget = WeeklyBudget()
    log(budget.summary_line())
    if budget.exhausted():
        log("weekly API budget exhausted; research skipped (resets next week).")
        # Deliberately silent: the morning digest reports the skip.
        return 0

    attempts = max(1, args.retries + 1)
    rc = 1
    for attempt in range(1, attempts + 1):
        if dt.datetime.now(IST) >= deadline:
            log("deadline exceeded before an attempt could run; stopping.")
            rc = 4
            break
        rc = _run_session(args, attempt, rounds, minutes)
        if rc == 0:
            log(f"attempt {attempt}: session finished OK")
            break
        if rc == 3:
            log(f"attempt {attempt}: another session holds the lock; not retrying.")
            return 3
        if rc == 2:
            log(f"attempt {attempt}: configuration error; not retrying.")
            return 2
        log(f"attempt {attempt}: session FAILED (rc={rc})")
        if attempt < attempts:
            backoff = args.backoff
            if dt.datetime.now(IST) + dt.timedelta(seconds=backoff) >= deadline:
                log("no time left for another attempt within the deadline.")
                break
            log(f"backing off {backoff}s before retry…")
            time.sleep(backoff)

    db = SoundScoutDB(args.db or DEFAULT_DB)

    # ---- daily report -------------------------------------------------- #
    report_paths = None
    if args.report:
        try:
            gen = ReportGenerator(db_path=args.db or DEFAULT_DB)
            day = dt.datetime.now(IST).strftime("%Y-%m-%d")
            md_path, html_path = gen.generate_daily_report(day=day)
            report_paths = (md_path, html_path)
            log(f"daily report: {md_path} | {html_path}")
        except Exception as exc:  # noqa: BLE001 - report failure must not crash the run
            log(f"daily report generation FAILED: {type(exc).__name__}: {exc}")

    # ---- radar refresh (official sources only; no API budget) ----------- #
    if rc == 0:
        _refresh_radar(db, log)

    # ---- notification -------------------------------------------------- #
    # Deliberately NONE. The night run is silent; the 09:00 IST morning digest
    # reports what it produced (see run_digest). This is why no Telegram message
    # is sent overnight.

    if rc != 0:
        log(f"run finished with failure rc={rc}")
    else:
        log("run finished OK")
    return rc


def _last_run_line(db):
    """One honest line summarising the most recent research run."""
    try:
        s = db.get_last_run_summary()
    except Exception:  # noqa: BLE001
        s = None
    if not isinstance(s, dict):
        return "Last research run: none recorded yet."
    duration = "unknown"
    try:
        if s.get("started") and s.get("finished"):
            a = dt.datetime.fromisoformat(str(s["started"]))
            b = dt.datetime.fromisoformat(str(s["finished"]))
            duration = "%d min" % round((b - a).total_seconds() / 60)
    except Exception:  # noqa: BLE001
        pass
    return ("Last research run: {status} · {rounds} round(s) · {accepted} accepted · "
            "{duplicates} duplicate · {rejected} rejected · {errors} error(s) · "
            "duration {duration}").format(
        status=s.get("status") or "unknown",
        rounds=s.get("rounds") or 0,
        accepted=s.get("accepted") or 0,
        duplicates=s.get("duplicates") or 0,
        rejected=s.get("rejected") or 0,
        errors=s.get("errors") or 0,
        duration=duration,
    )


def run_digest(args):
    """Send the morning report (09:00 IST). Weekly summary instead on Sunday."""
    rr.load_env_file()
    now = dt.datetime.now(IST)
    log("=" * 68)
    weekly = args.weekly or (not getattr(args, "daily", False) and now.weekday() == 6)
    if weekly:
        log("morning digest: Sunday -> weekly summary")
        return run_weekly(args)

    log(f"morning digest ({now.strftime('%Y-%m-%d %H:%M:%S IST')})")
    db = SoundScoutDB(args.db or DEFAULT_DB)
    budget = WeeklyBudget()
    day = now.strftime("%Y-%m-%d")

    findings, ranked = [], []
    try:
        start, end = ReportGenerator()._ist_day_bounds(day)
        findings, ranked = _ranked_findings(db, start, end, args.summary_top_n)
    except Exception as exc:  # noqa: BLE001
        log(f"digest: could not read findings: {exc}")

    free = sum(1 for f in findings if (f.get("free_status") or "").lower() == "free")
    subject = f"SoundScout AI: {len(findings)} new sound(s) — {day}"
    body = "\n".join([
        f"SoundScout AI — morning update ({day} IST)",
        "",
        _last_run_line(db),
        "",
        f"New discoveries today: {len(findings)} ({free} free)",
        "",
        _best_discoveries_text(ranked) if ranked else "No new discoveries today.",
        "",
        f"OpenRouter: {budget.summary_line()}",
    ])
    try:
        _report_notifier().send(subject, body)
        log("morning digest sent")
    except Exception as exc:  # noqa: BLE001
        log(f"digest send error: {exc}")
    return 0


def main():
    global _LOG_FH
    ap = argparse.ArgumentParser(description="SoundScout AI scheduled research")
    ap.add_argument("--rounds", type=int, default=None,
                    help="override rounds (default: 3 daily, 6 on Saturday)")
    ap.add_argument("--duration-minutes", type=float, default=None,
                    help="override duration (default: 15 daily, 60 on Saturday)")
    ap.add_argument("--categories", default="", help="comma-separated genres/resource types")
    ap.add_argument("--max-results", type=int, default=12)
    ap.add_argument("--max-pages", type=int, default=8)
    ap.add_argument("--max-findings", type=int, default=5)
    ap.add_argument("--retries", type=int, default=2, help="retry attempts after the first")
    ap.add_argument("--backoff", type=int, default=120, help="seconds between attempts")
    ap.add_argument("--max-minutes", type=int, default=480,
                    help="hard cap when started after 09:00 IST")
    ap.add_argument("--ignore-deadline", action="store_true")
    ap.add_argument("--report", dest="report", action="store_true", default=True)
    ap.add_argument("--no-report", dest="report", action="store_false")
    ap.add_argument("--notify", dest="notify", action="store_true", default=True)
    ap.add_argument("--no-notify", dest="notify", action="store_false")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--weekly", action="store_true",
                    help="generate + notify the weekly report only (no research session)")
    ap.add_argument("--digest", action="store_true",
                    help="send the 09:00 IST morning report (weekly summary on Sunday)")
    ap.add_argument("--daily", action="store_true",
                    help="with --digest, force the daily digest even on a Sunday")
    ap.add_argument("--summary-top-n", type=int, default=5,
                    help="how many best discoveries to include in the notification")
    args = ap.parse_args()

    os.makedirs(LOG_DIR, exist_ok=True)
    logfile = os.path.join(LOG_DIR, f"schedule_{dt.datetime.now(IST).date().isoformat()}.log")
    _LOG_FH = open(logfile, "a", encoding="utf-8")
    try:
        if getattr(args, "digest", False):
            return run_digest(args)
        return run(args)
    finally:
        if _LOG_FH:
            _LOG_FH.close()


if __name__ == "__main__":
    raise SystemExit(main())
