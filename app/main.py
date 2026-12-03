"""Main Flask application for the SoundScout AI dashboard.

Serves a live research dashboard backed entirely by the SQLite database
(``research_status`` / ``research_runs`` / ``findings``), so progress survives
restarts and is visible from any browser (including iPhone Safari).

Security: every route except ``/health`` and ``/static`` requires HTTP Basic
auth. Configure credentials in ``.env``::

    DASHBOARD_USER=soundscout
    DASHBOARD_PASSWORD=<choose a strong password>

If ``DASHBOARD_PASSWORD`` is unset the app refuses to serve protected routes
(HTTP 503), so an unauthenticated admin interface is never exposed by accident.
"""

from __future__ import annotations

import datetime as dt
import fcntl
import functools
import hmac
import os
import subprocess
import sys
from zoneinfo import ZoneInfo

from flask import (Flask, Response, jsonify, render_template, request,
                   send_from_directory)

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from app.database import SoundScoutDB  # noqa: E402
from app.security import build_limiter_from_env, log_event  # noqa: E402

REPORTS_DIR = os.path.join(PROJECT_ROOT, "reports")
LOGS_DIR = os.path.join(PROJECT_ROOT, "logs")
WORKFLOW_SCRIPT = os.path.join(PROJECT_ROOT, "scripts", "overnight_workflow.py")
SESSION_SCRIPT = os.path.join(PROJECT_ROOT, "scripts", "research_session.py")
RADAR_SCRIPT = os.path.join(PROJECT_ROOT, "scripts", "radar_scan.py")
RADAR_LOCK = os.path.join(PROJECT_ROOT, "logs", "radar.lock")
VENV_PY = os.path.join(PROJECT_ROOT, ".venv", "bin", "python")
IST = ZoneInfo("Asia/Kolkata")

app = Flask(__name__)
app.static_folder = "static"
app.template_folder = "templates"

# DB path is overridable for tests/tools; production uses the project DB.
_db_path = os.environ.get("SOUNDSCOUT_DB") or os.path.join(PROJECT_ROOT, "soundscout.db")
db = SoundScoutDB(_db_path)


# ---------------------------------------------------------------------- #
# Config / auth
# ---------------------------------------------------------------------- #
def _load_env_file(path):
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
    except OSError:
        pass


_load_env_file(os.path.join(PROJECT_ROOT, ".env"))

DASHBOARD_USER = os.environ.get("DASHBOARD_USER", "soundscout")
DASHBOARD_PASSWORD = os.environ.get("DASHBOARD_PASSWORD", "")

# Failed-login rate limiter (Priority 1). Process-local sliding window; see
# app/security.py. Configure with DASHBOARD_MAX_LOGIN_ATTEMPTS,
# DASHBOARD_LOGIN_WINDOW_SECONDS, DASHBOARD_LOCKOUT_SECONDS.
_LOGIN_LIMITER = build_limiter_from_env()


def _client_ip():
    """Best-effort real client IP.

    The dashboard binds to loopback and is reached through Caddy, which appends
    the client address it observed as the LAST ``X-Forwarded-For`` entry, so
    that entry (not a client-supplied first one) is the trustworthy value.
    """
    xff = request.headers.get("X-Forwarded-For")
    if xff:
        return xff.split(",")[-1].strip() or "unknown"
    return request.remote_addr or "unknown"


def _check_auth(auth):
    if not auth or auth.username != DASHBOARD_USER:
        return False
    return hmac.compare_digest(auth.password or "", DASHBOARD_PASSWORD)


def requires_auth(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        if not DASHBOARD_PASSWORD:
            return jsonify({
                "error": "dashboard auth is not configured",
                "hint": "set DASHBOARD_PASSWORD in /opt/soundscout-ai/.env",
            }), 503
        ip = _client_ip()
        allowed, retry_after = _LOGIN_LIMITER.check(ip)
        if not allowed:
            log_event("login_rate_limited", ip,
                      detail="retry_after=%ds" % retry_after)
            return Response(
                "Too many failed login attempts. Try again later.", 429,
                {
                    "WWW-Authenticate": 'Basic realm="SoundScout AI"',
                    "Retry-After": str(retry_after),
                },
            )
        auth = request.authorization
        if not _check_auth(auth):
            _LOGIN_LIMITER.record_failure(ip)
            log_event("login_failed", ip,
                      username=(auth.username if auth else None))
            return Response(
                "Authentication required.", 401,
                {"WWW-Authenticate": 'Basic realm="SoundScout AI"'},
            )
        if _LOGIN_LIMITER.record_success(ip):
            log_event("login_success", ip, username=auth.username)
        return fn(*args, **kwargs)
    return wrapper


# ---------------------------------------------------------------------- #
# Helpers
# ---------------------------------------------------------------------- #
def _next_run_ist():
    """Always None: Priority 2 removed all scheduled/automatic research.

    Kept so existing callers/UI templates keep working; a session starts only
    from an explicit user action.
    """
    return None


def _is_running():
    st = db.get_status()
    return (st.get("state") or "").lower() == "running"


def _elapsed_seconds(started_at):
    """Seconds since ``started_at`` (UTC text), or None if unknown."""
    if not started_at:
        return None
    try:
        started = dt.datetime.strptime(str(started_at), "%Y-%m-%d %H:%M:%S")
    except (ValueError, TypeError):
        return None
    return max(0, int((dt.datetime.utcnow() - started).total_seconds()))


def _start_session(*, rounds, duration, categories=None, max_results=None,
                   max_pages=None, max_findings=None, dry_run=False):
    """Launch ONE bounded research session as a detached subprocess.

    ``rounds`` and ``duration`` (seconds) bound the session; it terminates on
    its own and is never rescheduled.
    """
    os.makedirs(LOGS_DIR, exist_ok=True)
    cmd = [
        VENV_PY, SESSION_SCRIPT, "--trigger", "dashboard",
        "--rounds", str(int(rounds)), "--duration", str(int(duration)),
    ]
    if categories:
        cmd += ["--categories", ",".join(str(c) for c in categories)]
    if max_results:
        cmd += ["--max-results", str(int(max_results))]
    if max_pages:
        cmd += ["--max-pages", str(int(max_pages))]
    if max_findings:
        cmd += ["--max-findings", str(int(max_findings))]
    if dry_run:
        cmd += ["--dry-run"]
    log_path = os.path.join(LOGS_DIR, "manual.log")
    log_fh = open(log_path, "a", encoding="utf-8")
    env = os.environ.copy()
    env.setdefault("TZ", "Asia/Kolkata")
    proc = subprocess.Popen(
        cmd, cwd=PROJECT_ROOT, env=env, stdout=log_fh, stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    return proc.pid


# ---------------------------------------------------------------------- #
# Pages
# ---------------------------------------------------------------------- #
@app.route("/")
@requires_auth
def index():
    return render_template("index.html")


# ---------------------------------------------------------------------- #
# Live status API
# ---------------------------------------------------------------------- #
@app.route("/api/status")
@requires_auth
def api_status():
    st = db.get_status()
    last_success = db.get_last_successful_run()
    running = _is_running()
    rounds = []
    if running and st.get("run_id"):
        rounds = db.get_runs_for_run_id(st["run_id"])
    totals = db.get_run_totals(st["run_id"]) if st.get("run_id") else {
        "rounds": 0, "rounds_finished": 0, "discovered": 0, "fetched": 0,
        "accepted": 0, "rejected": 0, "duplicate": 0, "errors": 0, "saved": 0,
    }
    session_totals = {
        "searches_completed": totals["rounds_finished"],
        "sources_processed": totals["fetched"],
        "findings_discovered": totals["accepted"],
        "new_findings_saved": totals["saved"],
        "duplicates_skipped": totals["duplicate"],
        "irrelevant_rejected": totals["rejected"],
        "errors": totals["errors"],
    }
    return jsonify({
        "state": st.get("state") or "Idle",
        "running": running,
        "run_id": st.get("run_id"),
        "trigger": st.get("trigger"),
        "round_number": st.get("round_number") or 0,
        "total_rounds": st.get("total_rounds") or 0,
        "current_topic": st.get("current_topic"),
        "current_category": st.get("current_category"),
        "phase": st.get("phase"),
        "progress": st.get("progress"),
        "detail": st.get("detail"),
        "last_error": st.get("last_error"),
        "started_at": st.get("started_at"),
        "updated_at": st.get("updated_at"),
        "last_success_at": st.get("last_success_at"),
        "last_run_finished_at": st.get("last_run_finished_at"),
        "last_run_state": st.get("last_run_state"),
        "last_successful_run": last_success,
        "next_run_at": _next_run_ist(),
        "scheduled": False,
        "stop_requested": bool(st.get("stop_requested")),
        "rounds_limit": st.get("rounds_limit") or 0,
        "duration_limit": st.get("duration_limit") or 0,
        "elapsed_seconds": _elapsed_seconds(st.get("started_at")) if running else None,
        "session": session_totals,
        "totals": {
            "findings": db.count_findings(),
            "new_today": db.count_new_today(),
            "bookmarked": db.count_bookmarked(),
        },
        "current_rounds": [
            {
                "round_number": r.get("round_number"),
                "topic": r.get("topic"),
                "category": r.get("category"),
                "status": r.get("status"),
                "sources_discovered": r.get("sources_discovered"),
                "sources_fetched": r.get("sources_fetched"),
                "findings_accepted": r.get("findings_accepted"),
                "findings_rejected": r.get("findings_rejected"),
                "findings_duplicate": r.get("findings_duplicate"),
                "errors": r.get("errors"),
                "message": r.get("message"),
            }
            for r in rounds
        ],
    })


def _flag(name):
    """Parse a tri-state 0/1 query flag: returns 1, 0, or None (unset)."""
    raw = request.args.get(name)
    if raw in (None, "", "any"):
        return None
    return 1 if raw in ("1", "true", "yes", "on") else 0


def _num(name):
    raw = request.args.get(name)
    if raw in (None, ""):
        return None
    try:
        return float(raw)
    except ValueError:
        return None


@app.route("/api/findings")
@requires_auth
def api_findings():
    category = request.args.get("category") or None
    topic = request.args.get("topic") or None
    date = request.args.get("date") or None
    q = request.args.get("q") or None
    free_status = request.args.get("free_status") or None
    min_score = _num("min_score")
    max_price = _num("max_price")
    min_quality = _num("min_quality")
    verified = _flag("verified")
    bookmarked = _flag("bookmarked")
    tag = request.args.get("tag") or None
    genre = request.args.get("genre") or None
    sound_category = request.args.get("sound_category") or None
    creator = request.args.get("creator") or None
    source = request.args.get("source") or None
    sort = request.args.get("sort") or None
    try:
        limit = int(request.args.get("limit", 200))
    except ValueError:
        limit = 200
    newest = request.args.get("newest") in ("1", "true", "yes")
    findings = db.query_findings(
        category=category, topic=topic, date=date, min_score=min_score,
        free_status=free_status, q=q, limit=limit, newest_first=newest,
        verified=verified, bookmarked=bookmarked, max_price=max_price, sort=sort,
        tag=tag, genre=genre, sound_category=sound_category, min_quality=min_quality,
        creator=creator, source=source,
    )
    return jsonify({"findings": findings, "count": len(findings)})


@app.route("/api/search/nl")
@requires_auth
def api_search_nl():
    """Natural-language discovery search (deterministic keyword interpretation).

    Interprets the query into genre/category/price/keyword signals and ranks
    findings — NO LLM call, so it costs no API budget and never invents a match.
    """
    q = request.args.get("q") or ""
    try:
        from app.search import interpret, rank
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": f"search unavailable: {exc}"}), 500
    parsed = interpret(q)
    try:
        pool = db.query_findings(limit=500)
    except Exception:  # noqa: BLE001
        pool = []
    ranked = rank(pool, parsed)
    try:
        limit = int(request.args.get("limit", 30))
    except ValueError:
        limit = 30
    return jsonify({"query": q, "parsed": parsed,
                    "findings": ranked[:limit], "count": len(ranked)})


@app.route("/api/freesound")
@requires_auth
def api_freesound():
    """In-app Freesound search (free/CC-licensed sounds).

    Read-only search: links to Freesound's own preview MP3s and sound pages.
    Nothing is downloaded, proxied or stored. With no API key configured the
    response says so instead of erroring, so the UI degrades cleanly.
    """
    try:
        from app.freesound import FreesoundClient, FreesoundError
    except Exception as exc:  # noqa: BLE001
        return jsonify({"configured": False, "results": [], "count": 0,
                        "message": f"freesound client unavailable: {exc}"}), 500

    client = FreesoundClient()
    if not client.configured:
        return jsonify({
            "configured": False, "results": [], "count": 0,
            "message": ("No Freesound API key configured. Add FREESOUND_API_KEY to .env "
                        "(run scripts/freesound_setup.py set-key), then reload."),
        })

    q = (request.args.get("q") or "").strip()
    try:
        limit = int(request.args.get("limit", 12))
    except ValueError:
        limit = 12
    if not q:
        return jsonify({"configured": True, "results": [], "count": 0})
    try:
        results = client.search(q, limit=limit)
    except FreesoundError as exc:
        return jsonify({"configured": True, "results": [], "count": 0,
                        "error": str(exc)}), 502
    return jsonify({"configured": True, "query": q, "results": results,
                    "count": len(results)})


@app.route("/api/bookmark", methods=["POST"])
@requires_auth
def api_bookmark():
    """Toggle or set a finding's bookmark. Prevents duplicate bookmarks by
    construction: a finding is a single row, so the flag is simply flipped."""
    data = request.get_json(silent=True) or {}
    raw_id = data.get("id", request.args.get("id"))
    try:
        finding_id = int(raw_id)
    except (TypeError, ValueError):
        return jsonify({"success": False, "message": "invalid finding id"}), 400

    if "bookmarked" in data or "bookmarked" in request.args:
        raw = data.get("bookmarked", request.args.get("bookmarked"))
        want = raw in (True, 1, "1", "true", "yes", "on")
        ok = db.set_bookmark(finding_id, want)
        if not ok:
            return jsonify({"success": False, "message": "finding not found"}), 404
        state = want
    else:
        state = db.toggle_bookmark(finding_id)
        if state is None:
            return jsonify({"success": False, "message": "finding not found"}), 404

    return jsonify({"success": True, "id": finding_id, "bookmarked": bool(state),
                    "bookmarked_total": db.count_bookmarked()})


@app.route("/api/sessions")
@requires_auth
def api_sessions():
    """Research history grouped by session (run_id)."""
    try:
        limit = int(request.args.get("limit", 50))
    except ValueError:
        limit = 50
    return jsonify({"sessions": db.get_sessions(limit=limit)})


@app.route("/api/categories")
@requires_auth
def api_categories():
    return jsonify({
        "categories": db.get_categories(),
        "counts": db.count_by_category(),
    })


def _weekly_budget_summary():
    """Best-effort weekly API-budget summary for the dashboard (never raises)."""
    try:
        from app.research.budget import WeeklyBudget
        return WeeklyBudget().summary()
    except Exception:  # noqa: BLE001 - dashboard must render even if budget file is unreadable
        return None


@app.route("/api/stats")
@requires_auth
def api_stats():
    """Read-only aggregates powering the overview charts (additive endpoint)."""
    try:
        history = db.get_daily_history(days=30)
    except Exception:  # noqa: BLE001
        history = []
    activity = [
        {"day": h.get("day"),
         "accepted": int(h.get("accepted") or 0),
         "rounds": int(h.get("rounds") or 0)}
        for h in reversed(history)  # oldest -> newest for the trend chart
    ]
    return jsonify({
        "genres": db.count_by_genre(),
        "categories": db.count_by_category(),
        "quality": db.quality_histogram(5),
        "activity": activity,
        "weekly_spend": _weekly_budget_summary(),
        "top_creators": db.count_by_creator(12),
    })


@app.route("/api/library", methods=["GET", "POST"])
@requires_auth
def api_library():
    """Personal sound library (metadata only, additive table). GET lists items
    joined with their finding; POST adds/updates one."""
    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        raw = data.get("finding_id", data.get("id"))
        try:
            finding_id = int(raw)
        except (TypeError, ValueError):
            return jsonify({"success": False, "message": "invalid finding id"}), 400
        status = (data.get("status") or "want").strip() or "want"
        db.add_library_item(finding_id, status=status, note=data.get("note"))
        return jsonify({"success": True, "finding_id": finding_id,
                        "ids": sorted(db.library_ids())})
    status = request.args.get("status") or None
    items = db.get_library(status=status)
    return jsonify({"items": items, "count": len(items), "ids": sorted(db.library_ids())})


@app.route("/api/library/<int:finding_id>", methods=["PATCH", "DELETE"])
@requires_auth
def api_library_item(finding_id):
    """Update status/note for, or remove, one library item."""
    if request.method == "DELETE":
        db.remove_library_item(finding_id)
        return jsonify({"success": True, "finding_id": finding_id,
                        "ids": sorted(db.library_ids())})
    data = request.get_json(silent=True) or {}
    db.set_library_item(finding_id, status=data.get("status"), note=data.get("note"))
    return jsonify({"success": True, "finding_id": finding_id})


@app.route("/api/samplepacks")
@requires_auth
def api_samplepacks():
    """Sample-pack intelligence: findings that are downloadable sound libraries.

    Same filter set as /api/findings, restricted to pack/preset/plugin
    categories (or rows carrying a sample_count). Additive — nothing else changes.
    """
    def _flag_local(name):
        raw = request.args.get(name)
        if raw in (None, "", "any"):
            return None
        return 1 if raw in ("1", "true", "yes", "on") else 0

    def _num_local(name):
        raw = request.args.get(name)
        if raw in (None, ""):
            return None
        try:
            return float(raw)
        except ValueError:
            return None

    try:
        limit = int(request.args.get("limit", 200))
    except ValueError:
        limit = 200
    findings = db.query_findings(
        category=request.args.get("pack_type") or request.args.get("category") or None,
        genre=request.args.get("genre") or None,
        creator=request.args.get("creator") or None,
        free_status=request.args.get("free_status") or None,
        date=request.args.get("date") or None,
        q=request.args.get("q") or None,
        tag=request.args.get("tag") or None,
        min_score=_num_local("min_score"),
        min_quality=_num_local("min_quality"),
        max_price=_num_local("max_price"),
        verified=_flag_local("verified"),
        bookmarked=_flag_local("bookmarked"),
        sort=request.args.get("sort") or None,
        newest_first=request.args.get("newest") in ("1", "true", "yes"),
        limit=limit, pack_only=True,
    )
    return jsonify({"findings": findings, "count": len(findings)})


@app.route("/api/trends")
@requires_auth
def api_trends():
    """Official Splice weekly chart snapshots + honest genre spotlights.

    Returns stored snapshots only — ``available: false`` when nothing has been
    captured yet (never a fabricated ranking). ``spotlight`` is a keyword match
    over the official pack chart, labelled ``matched: true``.
    """
    packs = db.get_latest_trends("splice", "packs")
    labels = db.get_latest_trends("splice", "labels")
    try:
        from app.trends.splice import annotate_genres, spotlight
        packs["rows"] = annotate_genres(packs.get("rows", []))
        spot = spotlight(packs.get("rows", []))
    except Exception:  # noqa: BLE001
        spot = {}
    return jsonify({
        "source": "splice",
        "charts": {"packs": packs, "labels": labels},
        "spotlight": spot,
    })


@app.route("/api/runs")
@requires_auth
def api_runs():
    return jsonify({
        "runs": db.get_recent_runs(limit=100),
        "history": db.get_daily_history(days=30),
    })

@app.route("/api/reports")
@requires_auth
def api_reports():
    items = []
    try:
        for name in sorted(os.listdir(REPORTS_DIR), reverse=True):
            if not name.endswith((".md", ".html")):
                continue
            full = os.path.join(REPORTS_DIR, name)
            items.append({
                "name": name,
                "url": f"/reports/{name}",
                "kind": "html" if name.endswith(".html") else "md",
                "size": os.path.getsize(full),
                "modified": dt.datetime.utcfromtimestamp(
                    os.path.getmtime(full)).strftime("%Y-%m-%d %H:%M:%S"),
            })
    except OSError:
        pass
    return jsonify({"reports": items})


@app.route("/reports/<path:filename>")
@requires_auth
def serve_report(filename):
    return send_from_directory(REPORTS_DIR, filename)


# ---------------------------------------------------------------------- #
# Plugin + Max for Live radar (Phase 7/8) — additive, budget-free
# ---------------------------------------------------------------------- #
def _radar_categories(kind):
    from app.radar.sources import categories_for
    if kind in ("plugin", "m4l"):
        return categories_for(kind)
    return sorted(set(categories_for("plugin")) | set(categories_for("m4l")))


def _radar_scan_running():
    """True while a radar_scan.py process holds the shared flock."""
    try:
        fh = open(RADAR_LOCK, "a+")
    except OSError:
        return False
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(fh, fcntl.LOCK_UN)
        return False
    except OSError:
        return True
    finally:
        fh.close()


def _start_radar_scan(kind):
    os.makedirs(LOGS_DIR, exist_ok=True)
    log_fh = open(os.path.join(LOGS_DIR, "radar_scan.log"), "a")
    env = os.environ.copy()
    proc = subprocess.Popen(
        [VENV_PY, RADAR_SCRIPT, "--kind", kind],
        cwd=PROJECT_ROOT, env=env, stdout=log_fh, stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    return proc.pid


@app.route("/api/radar")
@requires_auth
def api_radar():
    """Plugin / Max for Live radar items (additive read-only endpoint)."""
    kind = request.args.get("kind") or None
    if kind not in ("plugin", "m4l", None):
        kind = None
    try:
        limit = int(request.args.get("limit", 300))
    except ValueError:
        limit = 300
    fmt = request.args.get("format") or None
    items = db.get_radar_items(
        kind=kind,
        status=request.args.get("status") or None,
        category=request.args.get("category") or None,
        genre=request.args.get("genre") or None,
        os=request.args.get("os") or None,
        fmt=fmt,
        free_status=request.args.get("free") or None,
        developer=request.args.get("developer") or None,
        q=request.args.get("q") or None,
        since=request.args.get("since") or None,
        include_articles=request.args.get("articles") not in ("0", "false", "no"),
        watchlist_only=request.args.get("watchlist") in ("1", "true", "yes"),
        sort=request.args.get("sort") or "relevance",
        limit=limit,
    )
    return jsonify({
        "items": items,
        "count": len(items),
        "stats": db.radar_stats(),
        "categories": _radar_categories(kind),
        "watched_ids": sorted(db.watch_ids()),
        "scanning": _radar_scan_running(),
    })


@app.route("/api/radar/watchlist", methods=["GET", "POST"])
@requires_auth
def api_radar_watchlist():
    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        raw = data.get("id", data.get("item_id"))
        try:
            item_id = int(raw)
        except (TypeError, ValueError):
            return jsonify({"success": False, "message": "invalid item id"}), 400
        if data.get("remove"):
            db.remove_watch(item_id)
        else:
            db.add_watch(item_id, note=data.get("note"))
        return jsonify({"success": True, "id": item_id,
                        "watched_ids": sorted(db.watch_ids()),
                        "stats": db.radar_stats()})
    return jsonify({"items": db.get_radar_items(watchlist_only=True),
                    "watched_ids": sorted(db.watch_ids()),
                    "developers": db.list_developers(),
                    "stats": db.radar_stats()})


@app.route("/api/radar/watchlist/<int:item_id>", methods=["PATCH", "DELETE"])
@requires_auth
def api_radar_watchlist_item(item_id):
    if request.method == "DELETE":
        db.remove_watch(item_id)
        return jsonify({"success": True, "id": item_id,
                        "watched_ids": sorted(db.watch_ids())})
    data = request.get_json(silent=True) or {}
    db.set_watch_note(item_id, data.get("note"))
    return jsonify({"success": True, "id": item_id})


@app.route("/api/radar/developers", methods=["GET", "POST", "DELETE"])
@requires_auth
def api_radar_developers():
    if request.method == "GET":
        return jsonify({"developers": db.list_developers()})
    data = request.get_json(silent=True) or {}
    developer = (data.get("developer") or "").strip()
    if not developer:
        return jsonify({"success": False, "message": "developer required"}), 400
    if request.method == "DELETE":
        db.unfollow_developer(developer)
    else:
        db.follow_developer(developer)
    return jsonify({"success": True, "developers": db.list_developers()})


@app.route("/api/radar/scan", methods=["POST"])
@requires_auth
def api_radar_scan():
    """Launch ONE bounded radar scan (SearXNG only — no API budget)."""
    if _radar_scan_running():
        return jsonify({"success": False,
                        "message": "A radar scan is already running."}), 409
    data = request.get_json(silent=True) or {}
    kind = (data.get("kind") or request.args.get("kind") or "all").strip()
    if kind not in ("plugin", "m4l", "all"):
        return jsonify({"success": False, "message": "kind must be plugin|m4l|all"}), 400
    try:
        pid = _start_radar_scan(kind)
    except Exception as exc:  # noqa: BLE001
        return jsonify({"success": False, "message": f"failed to start: {exc}"}), 500
    return jsonify({"success": True, "pid": pid, "kind": kind,
                    "message": f"Radar scan started ({kind})."}), 202


@app.route("/api/run", methods=["POST"])
@requires_auth
def api_run():
    """Start ONE bounded research session (explicit user action only)."""
    if _is_running():
        return jsonify({
            "success": False,
            "message": "A research session is already in progress.",
            "state": db.get_status().get("state"),
        }), 409

    # Accept a JSON body (dashboard) or query params (backward compatible).
    data = request.get_json(silent=True) or {}

    def _pick(name, cast, default=None):
        value = data.get(name, request.args.get(name))
        if value in (None, ""):
            return default
        return cast(value)

    try:
        from app.research.topics import (
            list_genres, list_resource_types, session_defaults,
        )
        defaults = session_defaults()

        rounds_raw = _pick("rounds", int, None)
        rounds = defaults["rounds"] if rounds_raw is None else rounds_raw

        duration_s = _pick("duration_s", int, None)
        duration_min = _pick("duration_minutes", float, None)
        if duration_s is not None:
            duration = duration_s
        elif duration_min is not None:
            duration = int(duration_min * 60)
        else:
            duration = int(defaults["duration_minutes"] * 60)

        max_results = _pick("max_results", int)
        max_pages = _pick("max_pages", int)
        max_findings = _pick("max_findings", int)

        raw_categories = data.get("categories", request.args.get("categories"))
        if isinstance(raw_categories, str):
            categories = [c.strip() for c in raw_categories.split(",") if c.strip()]
        elif isinstance(raw_categories, (list, tuple)):
            categories = [str(c).strip() for c in raw_categories if str(c).strip()]
        else:
            categories = []
    except ValueError as exc:
        return jsonify({"success": False, "message": f"invalid parameter: {exc}"}), 400
    except Exception as exc:  # noqa: BLE001 - topic strategy unreadable
        return jsonify({"success": False, "message": f"topic strategy error: {exc}"}), 500

    if rounds <= 0:
        return jsonify({"success": False, "message": "rounds must be >= 1"}), 400
    if duration <= 0:
        return jsonify({"success": False, "message": "duration must be > 0"}), 400

    valid = set(list_genres()) | set(list_resource_types())
    unknown = [c for c in categories if c not in valid]
    if unknown:
        return jsonify({
            "success": False,
            "message": f"unknown categories: {', '.join(unknown)}",
        }), 400

    db.clear_stop_request()
    try:
        pid = _start_session(
            rounds=rounds, duration=duration, categories=categories,
            max_results=max_results, max_pages=max_pages,
            max_findings=max_findings,
        )
    except Exception as exc:  # noqa: BLE001
        return jsonify({"success": False, "message": f"failed to start: {exc}"}), 500

    return jsonify({
        "success": True,
        "message": (f"Research session started ({rounds} rounds, "
                    f"{int(duration / 60)} min max)."),
        "pid": pid,
        "rounds": rounds,
        "duration_seconds": int(duration),
        "categories": categories,
    }), 202


@app.route("/api/stop", methods=["POST"])
@requires_auth
def api_stop():
    """Request that the running session stop at the next safe point."""
    if not _is_running():
        return jsonify({
            "success": False,
            "message": "No research session is running.",
            "state": db.get_status().get("state"),
        }), 409
    db.request_stop()
    return jsonify({
        "success": True,
        "message": "Stop requested; the session ends after the current page.",
    }), 202


@app.route("/api/topics")
@requires_auth
def api_topics():
    """Expose the configurable topic strategy (genres, resource types,
    defaults) so the dashboard can render the selection UI."""
    try:
        from app.research.topics import session_defaults
        return jsonify(session_defaults())
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": f"topic strategy unavailable: {exc}"}), 500


# ---------------------------------------------------------------------- #
# Backwards-compatible JSON endpoints (kept for the old UI / scripts)
# ---------------------------------------------------------------------- #
@app.route("/findings")
@requires_auth
def list_findings():
    category = request.args.get("category")
    findings = db.get_all_findings(category=category, limit=50)
    return jsonify({"findings": findings, "count": db.count_findings(category=category)})


@app.route("/search")
@requires_auth
def search():
    query = request.args.get("q", "")
    category = request.args.get("category")
    if query:
        findings = db.search_findings(query, category=category)
    else:
        findings = db.get_all_findings(category=category, limit=20)
    return jsonify({"findings": findings, "count": len(findings)})


@app.route("/categories")
@requires_auth
def list_categories():
    return jsonify({"categories": db.get_categories()})


@app.route("/findings/count-by-category")
@requires_auth
def count_by_category():
    return jsonify({"counts": db.count_by_category()})


@app.route("/add-finding", methods=["POST"])
@requires_auth
def add_finding():
    data = request.get_json() or {}
    for field in ("source_url", "title"):
        if not data.get(field):
            return jsonify({"error": f"Missing required field: {field}"}), 400
    success = db.insert_finding(
        source_url=data["source_url"], title=data["title"],
        description=data.get("description", ""), price=data.get("price", ""),
        free_status=data.get("free_status", "unknown"),
        relevance_score=data.get("relevance_score", 0.0),
        category=data.get("category", "general"),
        filename=data.get("filename"),
    )
    if success:
        return jsonify({"success": True, "message": "Finding added successfully"})
    return jsonify({"success": False, "message": "Duplicate finding - not added"})


@app.route("/health")
def health():
    """Unauthenticated liveness probe (no sensitive data)."""
    return jsonify({"status": "ok", "message": "SoundScout AI running"})


def create_app():
    """Application factory."""
    return app


if __name__ == "__main__":
    port = int(os.environ.get("DASHBOARD_PORT", "80"))
    # Bind loopback by default: Caddy (127.0.0.1:8000) is the only intended
    # entry point, so the admin UI is never reachable directly over plain HTTP.
    host = os.environ.get("DASHBOARD_HOST", "127.0.0.1")
    app.run(host=host, port=port, debug=False, threaded=True)
