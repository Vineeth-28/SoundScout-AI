"""Database module for SoundScout AI.

Handles SQLite database creation and operations for storing
research results, history, and findings.

Schema is extended additively: the original ``findings`` / ``search_history``
/ ``categories`` tables are preserved unchanged, and two new tables track live
research progress so the dashboard can render state that survives restarts:

* ``research_runs``   - one row per research *round* (topic) with counters.
* ``research_status`` - a singleton row (id=1) with the CURRENT live state.
"""

import sqlite3
import os
from datetime import datetime, timedelta


def _utcnow():
    return datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")


# Categories that represent a downloadable sound library / preset / plugin
# (Phase 6 "Sample Pack Intelligence"). A finding is also treated as a pack when
# it carries a sample_count, so future findings surface even if categorised by
# genre. Purely a read-side view — the schema is unchanged.
SOUND_LIBRARY_CATEGORIES = (
    "Sample Packs", "Raw Audio Samples", "One-Shots", "FX",
    "Analog Bass Samples", "Gritty Bass Samples", "Growl Bass", "Wobble Bass",
    "Sub & Reese Bass", "Drum Loops & Percussion",
    "Wet / Unprocessed Sounds", "Serum Presets", "Synth Presets",
    "Plugins", "Sound Design Tutorials", "Producer Resources",
)


class SoundScoutDB:
    """Database handler for SoundScout AI research data."""

    def __init__(self, db_path=None):
        if db_path is None:
            db_path = os.path.join(os.path.dirname(__file__), "..", "soundscout.db")
        self.db_path = os.path.abspath(db_path)
        self._create_tables()

    def _get_connection(self):
        """Get a new database connection."""
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        return conn

    def _create_tables(self):
        """Create all required tables if they don't exist."""
        conn = self._get_connection()
        cursor = conn.cursor()

        # Research findings table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS findings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_url TEXT NOT NULL,
                title TEXT NOT NULL,
                description TEXT,
                price TEXT,
                free_status TEXT DEFAULT 'unknown',
                date_discovered TEXT NOT NULL,
                relevance_score REAL DEFAULT 0.0,
                category TEXT DEFAULT 'general',
                filename TEXT,
                verified INTEGER DEFAULT 0,
                bookmarked INTEGER DEFAULT 0,
                genre TEXT,
                sound_category TEXT,
                tags TEXT,
                producer TEXT,
                formats TEXT,
                sample_count INTEGER,
                license TEXT,
                commercial_use TEXT DEFAULT 'unknown',
                royalty_free TEXT DEFAULT 'unknown',
                quality_score REAL DEFAULT 0.0,
                UNIQUE(source_url, title)
            )
        """)

        # Search history table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS search_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                query TEXT NOT NULL,
                category TEXT,
                results_count INTEGER DEFAULT 0,
                date_searched TEXT NOT NULL
            )
        """)

        # Categories table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS categories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                description TEXT
            )
        """)

        # Insert default categories
        default_categories = [
            ("UK Bass", "UK Bass music sounds, samples, presets"),
            ("UK Garage", "UK Garage music sounds, samples, presets"),
            ("Dubstep", "Dubstep sounds, wobbles, growls, bass"),
            ("Riddim", "Riddim subgenre sounds and presets"),
            ("Trap", "Trap sounds, 808s and hi-hats"),
            ("Baile Funk", "Baile Funk rhythms and bass sounds"),
            ("Sample Packs", "Loop and one-shot sample packs"),
            ("Raw Audio Samples", "Raw / one-shot audio samples"),
            ("Analog Bass Samples", "Analog and sub bass samples"),
            ("Gritty Bass Samples", "Distorted, gritty bass samples"),
            ("Growl Bass", "Growl bass sounds and design"),
            ("Wobble Bass", "Wobble / LFO-modulated bass"),
            ("Wet / Unprocessed Sounds", "Wet and unprocessed raw sounds"),
            ("Serum Presets", "Xfer Serum preset packs"),
            ("Synth Presets", "Serum, Massive, other synth presets"),
            ("Plugins", "VST plugins and audio effects"),
            ("Sound Design Tutorials", "Sound design tutorials and courses"),
            ("Producer Resources", "General producer tools and resources"),
            ("Tutorials", "Sound design and music production tutorials"),
        ]
        for cat_name, cat_desc in default_categories:
            cursor.execute(
                "INSERT OR IGNORE INTO categories (name, description) VALUES (?, ?)",
                (cat_name, cat_desc),
            )

        # Additive migration: track whether a finding came from a successfully
        # fetched page (verified=1) or only from a search snippet (verified=0).
        existing_cols = [row[1] for row in cursor.execute("PRAGMA table_info(findings)")]
        if "verified" not in existing_cols:
            cursor.execute("ALTER TABLE findings ADD COLUMN verified INTEGER DEFAULT 0")
        # Additive migration: user bookmark/favourite flag (Priority 3).
        if "bookmarked" not in existing_cols:
            cursor.execute("ALTER TABLE findings ADD COLUMN bookmarked INTEGER DEFAULT 0")
        # Additive migration: music-intelligence fields (Priority 5). Every column
        # defaults to NULL/unknown, so old rows are unaffected and nothing is
        # invented for findings that never stated these facts.
        music_cols = {
            "genre": "TEXT", "sound_category": "TEXT", "tags": "TEXT",
            "producer": "TEXT", "formats": "TEXT", "sample_count": "INTEGER",
            "license": "TEXT", "commercial_use": "TEXT DEFAULT 'unknown'",
            "royalty_free": "TEXT DEFAULT 'unknown'", "quality_score": "REAL DEFAULT 0.0",
        }
        for col, decl in music_cols.items():
            if col not in existing_cols:
                cursor.execute(f"ALTER TABLE findings ADD COLUMN {col} {decl}")

        # ---- live research progress (additive) ----------------------------- #
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS research_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT NOT NULL,
                round_number INTEGER NOT NULL,
                total_rounds INTEGER DEFAULT 0,
                topic TEXT NOT NULL,
                category TEXT,
                status TEXT NOT NULL DEFAULT 'Running',
                trigger TEXT DEFAULT 'cron',
                started_at TEXT NOT NULL,
                finished_at TEXT,
                queries TEXT,
                sources_discovered INTEGER DEFAULT 0,
                sources_fetched INTEGER DEFAULT 0,
                findings_accepted INTEGER DEFAULT 0,
                findings_rejected INTEGER DEFAULT 0,
                findings_duplicate INTEGER DEFAULT 0,
                errors INTEGER DEFAULT 0,
                message TEXT
            )
        """)
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_runs_run_id ON research_runs(run_id)"
        )
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_runs_started ON research_runs(started_at)"
        )

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS research_status (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                state TEXT NOT NULL DEFAULT 'Idle',
                run_id TEXT,
                trigger TEXT,
                round_number INTEGER DEFAULT 0,
                total_rounds INTEGER DEFAULT 0,
                current_topic TEXT,
                current_category TEXT,
                phase TEXT,
                progress TEXT,
                detail TEXT,
                last_error TEXT,
                started_at TEXT,
                updated_at TEXT,
                last_success_at TEXT,
                last_run_finished_at TEXT,
                last_run_state TEXT,
                next_run_at TEXT,
                stop_requested INTEGER DEFAULT 0,
                rounds_limit INTEGER DEFAULT 0,
                duration_limit INTEGER DEFAULT 0
            )
        """)
        cursor.execute("INSERT OR IGNORE INTO research_status (id) VALUES (1)")

        # Additive migration for pre-existing databases that predate the
        # controlled-session columns. Backward compatible: each column is only
        # added when missing and defaults to 0, so old rows keep working.
        status_cols = [row[1] for row in cursor.execute("PRAGMA table_info(research_status)")]
        for col in ("stop_requested", "rounds_limit", "duration_limit"):
            if col not in status_cols:
                cursor.execute(
                    f"ALTER TABLE research_status ADD COLUMN {col} INTEGER DEFAULT 0"
                )

        # ---- weekly sound-trend snapshots (Phase 6, additive) -------------- #
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS trend_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source TEXT NOT NULL,
                chart TEXT NOT NULL,
                snapshot_date TEXT NOT NULL,
                rank INTEGER NOT NULL,
                name TEXT NOT NULL,
                creator TEXT,
                samples INTEGER,
                presets INTEGER,
                direction TEXT,
                delta INTEGER DEFAULT 0,
                score INTEGER DEFAULT 0,
                url TEXT,
                captured_at TEXT NOT NULL,
                UNIQUE(source, chart, snapshot_date, rank)
            )
        """)
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_trends_key "
            "ON trend_snapshots(source, chart, snapshot_date)"
        )

        # Personal sound library — ADDITIVE table (existing tables untouched).
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS library_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                finding_id INTEGER UNIQUE,
                status TEXT DEFAULT 'want',
                note TEXT,
                added_at TEXT
            )
            """
        )

        # Plugin + Max for Live radar — ADDITIVE tables (existing untouched).
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS radar_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL,
                dedupe_key TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                developer TEXT,
                category TEXT,
                version TEXT,
                release_date TEXT,
                status TEXT,
                os TEXT,
                formats TEXT,
                free_status TEXT,
                price TEXT,
                discount TEXT,
                description TEXT,
                genre TEXT,
                genres TEXT,
                relevance_score REAL DEFAULT 0,
                official_url TEXT,
                release_url TEXT,
                purchase_url TEXT,
                source_domain TEXT,
                ableton_compat TEXT,
                max_compat TEXT,
                verified INTEGER DEFAULT 0,
                first_seen_at TEXT,
                updated_at TEXT,
                discovered_at TEXT
            )
            """
        )
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS radar_watchlist (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                item_id INTEGER UNIQUE,
                note TEXT,
                added_at TEXT
            )
            """
        )
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS radar_developers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                developer TEXT UNIQUE,
                added_at TEXT
            )
            """
        )
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_radar_kind ON radar_items(kind, status)"
        )
        # Additive migration: flag editorial/roundup pages (kept, but filterable).
        radar_cols = [row[1] for row in cursor.execute("PRAGMA table_info(radar_items)")]
        if "article" not in radar_cols:
            cursor.execute("ALTER TABLE radar_items ADD COLUMN article INTEGER DEFAULT 0")

        conn.commit()
        conn.close()

    # ------------------------------------------------------------------ #
    # Findings (unchanged public API + richer querying)
    # ------------------------------------------------------------------ #
    def insert_finding(self, source_url, title, description="", price="", free_status="unknown",
                       relevance_score=0.0, category="general", filename=None, verified=0,
                       genre="", sound_category="", tags="", producer="", formats="",
                       sample_count=None, license="", commercial_use="unknown",
                       royalty_free="unknown", quality_score=0.0):
        """Insert a new finding, avoid duplicates via UNIQUE constraint.

        ``verified`` is 1 when the finding was confirmed by fetching the source
        page, 0 when it derives only from a search snippet.

        The music-intelligence fields (Priority 5) are optional and default to
        empty/unknown — callers must only pass values the source actually stated.
        ``tags`` may be a list or a comma-separated string.
        """
        conn = self._get_connection()
        cursor = conn.cursor()
        date_discovered = _utcnow()
        if isinstance(tags, (list, tuple, set)):
            tags = ", ".join(str(t) for t in tags)

        try:
            cursor.execute(
                """INSERT OR IGNORE INTO findings 
                   (source_url, title, description, price, free_status, date_discovered, 
                    relevance_score, category, filename, verified, genre, sound_category,
                    tags, producer, formats, sample_count, license, commercial_use,
                    royalty_free, quality_score) 
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (source_url, title, description, price, free_status, date_discovered,
                 relevance_score, category, filename, 1 if verified else 0,
                 genre or "", sound_category or "", tags or "", producer or "",
                 formats or "", sample_count, license or "",
                 commercial_use or "unknown", royalty_free or "unknown",
                 quality_score or 0.0),
            )
            conn.commit()
            success = cursor.rowcount > 0
        except Exception as e:
            print(f"Error inserting finding: {e}")
            success = False
        finally:
            conn.close()
        return success

    def get_all_findings(self, category=None, limit=None):
        """Get all findings, optionally filtered by category."""
        conn = self._get_connection()
        cursor = conn.cursor()

        # NOTE: SQLite (>=3.5x) rejects a NULL bound parameter in LIMIT with
        # "datatype mismatch", so only append the LIMIT clause when one is set.
        if category:
            query = """SELECT * FROM findings WHERE category = ?
                       ORDER BY relevance_score DESC, date_discovered DESC"""
            params = [category]
        else:
            query = """SELECT * FROM findings
                       ORDER BY relevance_score DESC, date_discovered DESC"""
            params = []
        if limit is not None:
            query += " LIMIT ?"
            params.append(limit)
        cursor.execute(query, params)

        rows = cursor.fetchall()
        conn.close()
        return [dict(row) for row in rows]

    def query_findings(self, category=None, topic=None, date=None, min_score=None,
                       free_status=None, q=None, limit=None, newest_first=False,
                       verified=None, bookmarked=None, max_price=None, sort=None,
                       tag=None, genre=None, sound_category=None, min_quality=None,
                       creator=None, source=None, pack_only=False):
        """Flexible findings query used by the dashboard API.

        ``topic``/``q`` match the title OR description. ``date`` matches the UTC
        date prefix of ``date_discovered`` (YYYY-MM-DD). ``verified`` (0/1) and
        ``bookmarked`` (0/1) filter on those flags; ``max_price`` keeps rows whose
        numeric price is <= the value (free/text prices are excluded — use the
        free-status filter for those). ``tag`` matches the comma-joined tag list,
        ``genre``/``sound_category`` match exactly, and ``min_quality`` filters on
        the computed quality score. Ordering is by relevance then recency, or
        strictly by recency when ``newest_first``/``sort='newest'`` is set.
        """
        conn = self._get_connection()
        cursor = conn.cursor()
        clauses = []
        params = []
        if category:
            clauses.append("category = ?")
            params.append(category)
        if free_status:
            clauses.append("free_status = ?")
            params.append(free_status)
        if min_score is not None:
            clauses.append("relevance_score >= ?")
            params.append(float(min_score))
        if min_quality is not None:
            clauses.append("quality_score >= ?")
            params.append(float(min_quality))
        if date:
            clauses.append("date_discovered LIKE ?")
            params.append(f"{date}%")
        if verified is not None:
            clauses.append("verified = ?")
            params.append(1 if verified else 0)
        if bookmarked is not None:
            clauses.append("bookmarked = ?")
            params.append(1 if bookmarked else 0)
        if genre:
            clauses.append("genre = ?")
            params.append(genre)
        if sound_category:
            clauses.append("sound_category = ?")
            params.append(sound_category)
        if tag:
            clauses.append("tags LIKE ?")
            params.append(f"%{tag}%")
        if creator:
            clauses.append("producer LIKE ?")
            params.append(f"%{creator}%")
        if source:
            clauses.append("source_url LIKE ?")
            params.append(f"%{source}%")
        if pack_only:
            placeholders = ",".join("?" * len(SOUND_LIBRARY_CATEGORIES))
            clauses.append(
                f"(category IN ({placeholders}) "
                "OR (sample_count IS NOT NULL AND sample_count > 0))"
            )
            params += list(SOUND_LIBRARY_CATEGORIES)
        if max_price is not None:
            # Keep only rows with a numeric price at or below the cap. Text
            # prices ("Free", "N/A") hold no digit and are filtered out here.
            clauses.append("(price GLOB '*[0-9]*' "
                           "AND CAST(REPLACE(REPLACE(price, '$', ''), ',', '') AS REAL) <= ?)")
            params.append(float(max_price))
        if topic:
            clauses.append("(title LIKE ? OR description LIKE ?)")
            params += [f"%{topic}%", f"%{topic}%"]
        if q:
            clauses.append("(title LIKE ? OR description LIKE ?)")
            params += [f"%{q}%", f"%{q}%"]
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        if newest_first or sort == "newest":
            order = "date_discovered DESC, id DESC"
        elif sort == "quality":
            order = "quality_score DESC, relevance_score DESC, date_discovered DESC"
        elif sort == "score":
            order = "relevance_score DESC, date_discovered DESC"
        elif sort == "price":
            order = ("(price GLOB '*[0-9]*') DESC, "
                     "CAST(REPLACE(price, '$', '') AS REAL) ASC")
        else:
            order = "relevance_score DESC, date_discovered DESC"
        query = f"SELECT * FROM findings{where} ORDER BY {order}"
        if limit is not None:
            query += " LIMIT ?"
            params.append(limit)
        cursor.execute(query, params)
        rows = cursor.fetchall()
        conn.close()
        return [dict(row) for row in rows]

    def set_bookmark(self, finding_id, bookmarked=True):
        """Set the bookmark flag for a finding. Returns True if a row changed."""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE findings SET bookmarked = ? WHERE id = ?",
            (1 if bookmarked else 0, finding_id),
        )
        conn.commit()
        changed = cursor.rowcount > 0
        conn.close()
        return changed

    def toggle_bookmark(self, finding_id):
        """Flip a finding's bookmark flag. Returns the new state, or None if absent."""
        conn = self._get_connection()
        cursor = conn.cursor()
        row = cursor.execute(
            "SELECT bookmarked FROM findings WHERE id = ?", (finding_id,)
        ).fetchone()
        if row is None:
            conn.close()
            return None
        new_state = 0 if row[0] else 1
        cursor.execute(
            "UPDATE findings SET bookmarked = ? WHERE id = ?",
            (new_state, finding_id),
        )
        conn.commit()
        conn.close()
        return bool(new_state)

    def count_bookmarked(self):
        conn = self._get_connection()
        n = conn.execute(
            "SELECT COUNT(*) FROM findings WHERE bookmarked = 1"
        ).fetchone()[0]
        conn.close()
        return n

    def get_findings_between(self, start_text, end_text=None):
        """Findings with ``start_text <= date_discovered < end_text`` (UTC text).

        Pass a single ``'YYYY-MM-DD'`` as ``start_text`` with ``end_text=None`` to
        match that whole UTC day; pass full ``'YYYY-MM-DD HH:MM:SS'`` bounds for a
        precise window (e.g. an IST calendar day converted to UTC).
        """
        conn = self._get_connection()
        cursor = conn.cursor()
        if end_text is None:
            cursor.execute(
                "SELECT * FROM findings WHERE date_discovered LIKE ? "
                "ORDER BY relevance_score DESC, date_discovered DESC",
                (start_text + "%",),
            )
        else:
            cursor.execute(
                "SELECT * FROM findings WHERE date_discovered >= ? "
                "AND date_discovered < ? "
                "ORDER BY relevance_score DESC, date_discovered DESC",
                (start_text, end_text),
            )
        rows = [dict(r) for r in cursor.fetchall()]
        conn.close()
        return rows

    def count_new_since(self, since_str):
        """Count findings discovered at or after ``since_str`` (UTC text)."""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT COUNT(*) FROM findings WHERE date_discovered >= ?", (since_str,)
        )
        n = cursor.fetchone()[0]
        conn.close()
        return n

    def count_new_today(self):
        """Count findings discovered today (UTC)."""
        today = datetime.utcnow().strftime("%Y-%m-%d")
        return self.count_findings_on(today)

    def count_findings_on(self, day):
        """Count findings whose date_discovered starts with ``day`` (YYYY-MM-DD)."""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT COUNT(*) FROM findings WHERE date_discovered LIKE ?", (f"{day}%",)
        )
        n = cursor.fetchone()[0]
        conn.close()
        return n

    def get_findings_by_source(self, source_url):
        """Get all findings from a specific source URL."""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM findings WHERE source_url = ?", (source_url,))
        rows = cursor.fetchall()
        conn.close()
        return [dict(row) for row in rows]

    def delete_finding(self, finding_id):
        """Delete a finding by ID."""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM findings WHERE id = ?", (finding_id,))
        conn.commit()
        conn.close()

    def search_findings(self, query, category=None):
        """Search findings by title or description."""
        conn = self._get_connection()
        cursor = conn.cursor()
        search_query = f"%{query}%"
        if category:
            cursor.execute(
                """SELECT * FROM findings WHERE (title LIKE ? OR description LIKE ?) 
                   AND category = ? ORDER BY relevance_score DESC""",
                (search_query, search_query, category),
            )
        else:
            cursor.execute(
                """SELECT * FROM findings WHERE title LIKE ? OR description LIKE ? 
                   ORDER BY relevance_score DESC""",
                (search_query, search_query),
            )
        rows = cursor.fetchall()
        conn.close()
        return [dict(row) for row in rows]

    def count_findings(self, category=None):
        """Count total findings."""
        conn = self._get_connection()
        cursor = conn.cursor()
        if category:
            cursor.execute("SELECT COUNT(*) FROM findings WHERE category = ?", (category,))
        else:
            cursor.execute("SELECT COUNT(*) FROM findings")
        count = cursor.fetchone()[0]
        conn.close()
        return count

    def count_by_category(self):
        """Return a list of {category, count} ordered by count desc."""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT category, COUNT(*) AS count FROM findings "
            "GROUP BY category ORDER BY count DESC"
        )
        counts = [{"category": r[0], "count": r[1]} for r in cursor.fetchall()]
        conn.close()
        return counts

    def count_by_genre(self):
        """Return {genre, count} grouped by the music-intelligence genre field.

        Rows with no genre fall back to their category so nothing is dropped.
        Ordered by count desc, then name.
        """
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT COALESCE(NULLIF(TRIM(genre), ''), category) AS g, "
            "COUNT(*) AS count FROM findings GROUP BY g ORDER BY count DESC, g"
        )
        rows = [{"genre": r[0] or "general", "count": int(r[1])} for r in cursor.fetchall()]
        conn.close()
        return rows

    def quality_histogram(self, buckets=5):
        """Bucket findings by quality_score over 0-10 (default 5 buckets)."""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT quality_score FROM findings")
        values = [r[0] for r in cursor.fetchall()]
        conn.close()
        width = 10.0 / max(1, int(buckets))
        hist = [{"lo": round(i * width, 1), "hi": round((i + 1) * width, 1), "count": 0}
                for i in range(int(buckets))]
        for v in values:
            try:
                score = float(v or 0.0)
            except (TypeError, ValueError):
                score = 0.0
            idx = min(int(buckets) - 1, max(0, int(score / width)))
            hist[idx]["count"] += 1
        return hist

    def rescore_quality(self, apply: bool = False):
        """Recompute ``quality_score`` from already-stored evidence.

        Uses the same deterministic, evidence-based ``quality_score()`` the
        pipeline uses — it reads the row's existing relevance/verified/licence/
        formats/sample_count/royalty_free/producer. Nothing new is inferred and
        no metadata is invented, so this is safe to run over historical rows.

        Returns a summary; with ``apply=False`` nothing is written.
        """
        from app.research.intelligence import quality_score
        conn = self._get_connection()
        conn.row_factory = sqlite3.Row
        rows = [dict(r) for r in conn.execute("SELECT * FROM findings")]
        changes = []
        for r in rows:
            try:
                old = float(r.get("quality_score") or 0.0)
            except (TypeError, ValueError):
                old = 0.0
            new = quality_score(r)
            if abs(new - old) > 0.004:
                changes.append((r["id"], old, new))
        before = [c[1] for c in changes]
        after = [c[2] for c in changes]
        if apply and changes:
            cur = conn.cursor()
            cur.executemany("UPDATE findings SET quality_score=? WHERE id=?",
                            [(new, fid) for fid, _old, new in changes])
            conn.commit()
        conn.close()
        return {
            "total": len(rows),
            "changed": len(changes),
            "applied": bool(apply and changes),
            "before_avg": round(sum(before) / len(before), 2) if before else 0.0,
            "after_avg": round(sum(after) / len(after), 2) if after else 0.0,
            "sample": [{"id": fid, "from": o, "to": n} for fid, o, n in changes[:10]],
        }

    def get_last_run_summary(self):
        """Aggregate the most recent research run (for the morning digest).

        Returns None when no run has ever been recorded, so callers can say so
        honestly rather than reporting a false success.
        """
        conn = self._get_connection()
        conn.row_factory = sqlite3.Row
        last = conn.execute("SELECT run_id FROM research_runs ORDER BY id DESC LIMIT 1").fetchone()
        if not last:
            conn.close()
            return None
        rid = last["run_id"]
        agg = conn.execute(
            "SELECT MIN(started_at) AS started, MAX(finished_at) AS finished, "
            "COUNT(*) AS rounds, SUM(findings_accepted) AS accepted, "
            "SUM(findings_rejected) AS rejected, SUM(findings_duplicate) AS duplicates, "
            "SUM(errors) AS errors, SUM(queries) AS queries "
            "FROM research_runs WHERE run_id = ?", (rid,)).fetchone()
        status_row = conn.execute(
            "SELECT status FROM research_runs WHERE run_id = ? ORDER BY id DESC LIMIT 1",
            (rid,)).fetchone()
        conn.close()
        out = dict(agg)
        out["run_id"] = rid
        out["status"] = status_row["status"] if status_row else "unknown"
        return out

    def count_by_creator(self, limit=20):
        """Return [{creator, count}] for findings with a producer, count desc."""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT TRIM(producer) AS p, COUNT(*) AS count FROM findings "
            "WHERE TRIM(COALESCE(producer, '')) <> '' "
            "GROUP BY p ORDER BY count DESC, p LIMIT ?",
            (int(limit),),
        )
        rows = [{"creator": r[0], "count": int(r[1])} for r in cursor.fetchall()]
        conn.close()
        return rows

    # ---- personal sound library (additive table) ------------------------- #
    def add_library_item(self, finding_id, status="want", note=None):
        """Add or update a finding in the personal library (upsert by finding)."""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute(
            "INSERT INTO library_items (finding_id, status, note, added_at) "
            "VALUES (?, ?, ?, ?) "
            "ON CONFLICT(finding_id) DO UPDATE SET "
            "status=excluded.status, "
            "note=COALESCE(excluded.note, library_items.note)",
            (int(finding_id), status, note, _utcnow()),
        )
        conn.commit()
        conn.close()

    def set_library_item(self, finding_id, status=None, note=None):
        """Update status and/or note for an existing library item."""
        sets, params = [], []
        if status is not None:
            sets.append("status=?"); params.append(status)
        if note is not None:
            sets.append("note=?"); params.append(note)
        if not sets:
            return
        params.append(int(finding_id))
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("UPDATE library_items SET " + ", ".join(sets) +
                       " WHERE finding_id=?", params)
        conn.commit()
        conn.close()

    def remove_library_item(self, finding_id):
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM library_items WHERE finding_id=?", (int(finding_id),))
        conn.commit()
        conn.close()

    def get_library(self, status=None, limit=500):
        """Return library items joined with their finding row (newest first)."""
        conn = self._get_connection()
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        sql = (
            "SELECT f.*, li.status AS library_status, li.note AS library_note, "
            "li.added_at AS library_added_at "
            "FROM library_items li JOIN findings f ON f.id = li.finding_id "
        )
        params = []
        if status:
            sql += "WHERE li.status = ? "
            params.append(status)
        sql += "ORDER BY li.added_at DESC, f.id DESC LIMIT ?"
        params.append(int(limit))
        cursor.execute(sql, params)
        rows = [dict(r) for r in cursor.fetchall()]
        conn.close()
        return rows

    def library_ids(self):
        """Return the set of finding ids currently in the library."""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT finding_id FROM library_items")
        ids = {int(r[0]) for r in cursor.fetchall()}
        conn.close()
        return ids

    # ---- plugin / Max for Live radar (additive tables) ------------------- #
    _RADAR_FIELDS = (
        "kind", "name", "developer", "category", "version", "release_date",
        "status", "os", "formats", "free_status", "price", "discount",
        "description", "genre", "relevance_score", "official_url",
        "release_url", "purchase_url", "source_domain", "ableton_compat",
        "max_compat", "verified", "article",
    )

    @staticmethod
    def _radar_key(name, developer):
        from app.research.dedupe import normalize_title
        return "%s|%s" % (normalize_title(name), normalize_title(developer))

    def upsert_radar_item(self, item):
        """Insert a radar item, or update it when a tracked field changed.

        Returns 'new' | 'update' | 'dupe' | 'blocked'. Denied domains are
        refused defensively even if a caller skipped the discovery gate.
        """
        from app.radar.sources import is_denied
        if is_denied(item.get("official_url") or "") or is_denied(item.get("source_domain") or ""):
            return "blocked"
        name = (item.get("name") or "").strip()
        if not name:
            return "blocked"
        key = self._radar_key(name, item.get("developer"))
        genres = item.get("genres")
        if isinstance(genres, (list, tuple)):
            genres = ",".join(str(g) for g in genres)
        now = _utcnow()
        conn = self._get_connection()
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        row = cur.execute("SELECT * FROM radar_items WHERE dedupe_key=?", (key,)).fetchone()
        if row is None:
            cols = self._RADAR_FIELDS
            vals = [item.get(f) for f in cols]
            cur.execute(
                "INSERT INTO radar_items (dedupe_key, genres, first_seen_at, updated_at, "
                "discovered_at, " + ", ".join(cols) + ") VALUES (?,?,?,?,?,"
                + ",".join("?" * len(cols)) + ")",
                [key, genres, now, now, now] + vals,
            )
            conn.commit()
            conn.close()
            return "new"

        old = dict(row)
        changed = False
        new_status = old.get("status")
        incoming_version = (item.get("version") or "").strip()
        if incoming_version and incoming_version != (old.get("version") or ""):
            changed = True
            new_status = "update"
        for f in ("price", "discount", "free_status", "description", "release_date",
                  "category", "formats", "os", "developer", "ableton_compat", "max_compat",
                  "article"):
            v = item.get(f)
            if v and v != (old.get(f) or ""):
                changed = True
        if not changed:
            conn.close()
            return "dupe"

        sets, params = [], []
        for f in self._RADAR_FIELDS:
            if f == "kind":
                continue
            v = item.get(f)
            if isinstance(v, (list, tuple)):
                v = ",".join(str(x) for x in v)
            if v not in (None, ""):
                sets.append(f + "=?")
                params.append(v)
        if genres:
            sets.append("genres=?")
            params.append(genres)
        sets.append("status=?")
        params.append(new_status)
        sets.append("updated_at=?")
        params.append(now)
        params.append(key)
        cur.execute("UPDATE radar_items SET " + ", ".join(sets) + " WHERE dedupe_key=?", params)
        conn.commit()
        conn.close()
        return "update"

    def get_radar_items(self, kind=None, status=None, category=None, genre=None, os=None,
                        fmt=None, free_status=None, developer=None, q=None, since=None,
                        include_articles=True, watchlist_only=False, sort="relevance",
                        limit=200):
        conn = self._get_connection()
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        sql = ("SELECT r.*, CASE WHEN w.item_id IS NULL THEN 0 ELSE 1 END AS watched, "
               "w.note AS note, w.added_at AS watched_at "
               "FROM radar_items r LEFT JOIN radar_watchlist w ON w.item_id = r.id")
        where, params = [], []
        if kind:
            where.append("r.kind=?"); params.append(kind)
        if status:
            where.append("r.status=?"); params.append(status)
        if category:
            where.append("r.category=?"); params.append(category)
        if genre:
            where.append("(r.genre=? OR r.genres LIKE ?)")
            params += [genre, "%" + genre + "%"]
        if os:
            where.append("r.os LIKE ?"); params.append("%" + os + "%")
        if fmt:
            where.append("r.formats LIKE ?"); params.append("%" + fmt + "%")
        if free_status:
            where.append("r.free_status=?"); params.append(free_status)
        if developer:
            where.append("r.developer LIKE ?"); params.append("%" + developer + "%")
        if q:
            where.append("(r.name LIKE ? OR r.description LIKE ? OR r.developer LIKE ? "
                         "OR r.category LIKE ?)")
            like = "%" + q + "%"
            params += [like, like, like, like]
        if since:
            # Release-date filter: use the real release date when a source
            # provided one, otherwise fall back to when we discovered it.
            where.append("COALESCE(NULLIF(r.release_date, ''), substr(r.discovered_at, 1, 10)) >= ?")
            params.append(str(since))
        if not include_articles:
            where.append("COALESCE(r.article, 0) = 0")
        if watchlist_only:
            where.append("w.item_id IS NOT NULL")
        if where:
            sql += " WHERE " + " AND ".join(where)
        order = {
            "newest": "r.discovered_at DESC, r.id DESC",
            "release": "r.release_date DESC, r.id DESC",
            "name": "r.name ASC",
            "relevance": "r.relevance_score DESC, r.discovered_at DESC",
        }.get(sort, "r.relevance_score DESC, r.discovered_at DESC")
        sql += " ORDER BY " + order + " LIMIT ?"
        params.append(int(limit))
        rows = [dict(r) for r in cur.execute(sql, params).fetchall()]
        conn.close()
        return rows

    def radar_watchlist_updates(self, limit=10):
        """Watched items that have a newer version/newer status — the 'alert'
        list behind 'receive alerts when watched plugins receive new versions'."""
        conn = self._get_connection()
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        rows = [dict(r) for r in cur.execute(
            "SELECT r.*, w.note AS note FROM radar_watchlist w "
            "JOIN radar_items r ON r.id = w.item_id "
            "WHERE r.status = 'update' "
            "ORDER BY r.updated_at DESC, r.id DESC LIMIT ?",
            (int(limit),)).fetchall()]
        conn.close()
        return rows

    def get_radar_item(self, item_id):
        conn = self._get_connection()
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT * FROM radar_items WHERE id=?", (int(item_id),)).fetchone()
        conn.close()
        return dict(row) if row else None

    def radar_stats(self):
        """Counts for the radar overview: by kind, by status, free, watched."""
        conn = self._get_connection()
        cur = conn.cursor()
        by_kind = {(r[0] or "unknown"): int(r[1]) for r in
                   cur.execute("SELECT kind, COUNT(*) FROM radar_items GROUP BY kind")}
        by_status = {(r[0] or "unknown"): int(r[1]) for r in
                     cur.execute("SELECT status, COUNT(*) FROM radar_items GROUP BY status")}
        free = int(cur.execute(
            "SELECT COUNT(*) FROM radar_items WHERE free_status='free'").fetchone()[0])
        total = int(cur.execute("SELECT COUNT(*) FROM radar_items").fetchone()[0])
        watched = int(cur.execute("SELECT COUNT(*) FROM radar_watchlist").fetchone()[0])
        developers = int(cur.execute("SELECT COUNT(*) FROM radar_developers").fetchone()[0])
        conn.close()
        return {"total": total, "by_kind": by_kind, "by_status": by_status,
                "free": free, "watched": watched, "developers_followed": developers}

    # ---- radar watchlist / followed developers --------------------------- #
    def add_watch(self, item_id, note=None):
        conn = self._get_connection()
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO radar_watchlist (item_id, note, added_at) VALUES (?,?,?) "
            "ON CONFLICT(item_id) DO UPDATE SET note=COALESCE(excluded.note, radar_watchlist.note)",
            (int(item_id), note, _utcnow()),
        )
        conn.commit()
        conn.close()

    def set_watch_note(self, item_id, note):
        conn = self._get_connection()
        cur = conn.cursor()
        cur.execute("UPDATE radar_watchlist SET note=? WHERE item_id=?", (note, int(item_id)))
        conn.commit()
        conn.close()

    def remove_watch(self, item_id):
        conn = self._get_connection()
        cur = conn.cursor()
        cur.execute("DELETE FROM radar_watchlist WHERE item_id=?", (int(item_id),))
        conn.commit()
        conn.close()

    def watch_ids(self):
        conn = self._get_connection()
        cur = conn.cursor()
        ids = {int(r[0]) for r in cur.execute("SELECT item_id FROM radar_watchlist")}
        conn.close()
        return ids

    def follow_developer(self, developer):
        developer = (developer or "").strip()
        if not developer:
            return
        conn = self._get_connection()
        cur = conn.cursor()
        cur.execute("INSERT OR IGNORE INTO radar_developers (developer, added_at) VALUES (?,?)",
                    (developer, _utcnow()))
        conn.commit()
        conn.close()

    def unfollow_developer(self, developer):
        conn = self._get_connection()
        cur = conn.cursor()
        cur.execute("DELETE FROM radar_developers WHERE developer=?", ((developer or "").strip(),))
        conn.commit()
        conn.close()

    def list_developers(self):
        conn = self._get_connection()
        cur = conn.cursor()
        rows = [{"developer": r[0], "added_at": r[1]} for r in
                cur.execute("SELECT developer, added_at FROM radar_developers ORDER BY developer")]
        conn.close()
        return rows

    def followed_developers(self):
        return {d["developer"].lower() for d in self.list_developers()}

    def get_categories(self):
        """Return the categories table rows."""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM categories ORDER BY name")
        rows = [dict(r) for r in cursor.fetchall()]
        conn.close()
        return rows

    # ------------------------------------------------------------------ #
    # Live research status (singleton row id=1)
    # ------------------------------------------------------------------ #
    def get_status(self):
        """Return the current research status as a dict."""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM research_status WHERE id = 1")
        row = cursor.fetchone()
        conn.close()
        return dict(row) if row else {}

    def update_status(self, **fields):
        """Update the singleton research_status row; always bumps updated_at."""
        if not fields:
            return
        fields["updated_at"] = _utcnow()
        # Restrict to real columns to avoid SQL injection via keys.
        allowed = {
            "state", "run_id", "trigger", "round_number", "total_rounds",
            "current_topic", "current_category", "phase", "progress", "detail",
            "last_error", "started_at", "updated_at", "last_success_at",
            "last_run_finished_at", "last_run_state", "next_run_at",
            "stop_requested", "rounds_limit", "duration_limit",
        }
        keys = [k for k in fields if k in allowed]
        assignments = ", ".join(f"{k} = ?" for k in keys)
        params = [fields[k] for k in keys]
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("INSERT OR IGNORE INTO research_status (id) VALUES (1)")
        cursor.execute(
            f"UPDATE research_status SET {assignments} WHERE id = 1", params
        )
        conn.commit()
        conn.close()

    # ------------------------------------------------------------------ #
    # Research run history
    # ------------------------------------------------------------------ #
    def request_stop(self):
        """Signal the running session to stop at the next safe point.

        Sets a persistent flag the session polls between page fetches and
        between rounds, so a stop takes effect promptly.
        """
        self.update_status(
            stop_requested=1, phase="stopping",
            detail="stop requested by user; finishing current page",
        )

    def clear_stop_request(self):
        """Clear the stop flag (called at the start of a new session)."""
        self.update_status(stop_requested=0)

    def is_stop_requested(self) -> bool:
        return bool(self.get_status().get("stop_requested"))

    def set_session_limits(self, rounds_limit=0, duration_limit=0):
        """Record the configured session bounds for the dashboard."""
        self.update_status(
            rounds_limit=int(rounds_limit or 0),
            duration_limit=int(duration_limit or 0),
        )

    def get_run_totals(self, run_id):
        """Aggregate per-round counters for ``run_id`` (dashboard progress)."""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute(
            """SELECT
                 COUNT(*) AS rounds,
                 SUM(CASE WHEN finished_at IS NOT NULL THEN 1 ELSE 0 END) AS rounds_finished,
                 SUM(sources_discovered) AS discovered,
                 SUM(sources_fetched) AS fetched,
                 SUM(findings_accepted) AS accepted,
                 SUM(findings_rejected) AS rejected,
                 SUM(findings_duplicate) AS duplicate,
                 SUM(errors) AS errors
               FROM research_runs WHERE run_id = ?""",
            (run_id,),
        )
        row = cursor.fetchone()
        conn.close()
        if not row or row["rounds"] is None:
            return {
                "rounds": 0, "rounds_finished": 0, "discovered": 0, "fetched": 0,
                "accepted": 0, "rejected": 0, "duplicate": 0, "errors": 0,
                "saved": 0,
            }
        totals = {k: int(row[k] or 0) for k in row.keys()}
        # Inserted findings ~= accepted - duplicates (dedupe runs before insert).
        totals["saved"] = max(0, totals["accepted"] - totals["duplicate"])
        return totals

    def start_run(self, run_id, trigger="cron", total_rounds=0):
        """Mark the beginning of a multi-round research run."""
        self.update_status(
            state="Running", run_id=run_id, trigger=trigger,
            round_number=0, total_rounds=total_rounds, current_topic=None,
            current_category=None, phase="starting", progress="starting",
            last_error=None, started_at=_utcnow(), last_run_state=None,
        )

    def start_round(self, run_id, round_number, total_rounds, topic, category,
                    trigger="cron"):
        """Insert a Running research_runs row and return its id."""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute(
            """INSERT INTO research_runs
               (run_id, round_number, total_rounds, topic, category, status,
                trigger, started_at)
               VALUES (?, ?, ?, ?, ?, 'Running', ?, ?)""",
            (run_id, round_number, total_rounds, topic, category, trigger, _utcnow()),
        )
        round_id = cursor.lastrowid
        conn.commit()
        conn.close()
        return round_id

    def finish_round(self, round_id, status, queries=None, discovered=0, fetched=0,
                     accepted=0, rejected=0, duplicate=0, errors=0, message=None):
        """Finalise a research_runs row with its counters and outcome."""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute(
            """UPDATE research_runs SET
                 status = ?, finished_at = ?, queries = ?, sources_discovered = ?,
                 sources_fetched = ?, findings_accepted = ?, findings_rejected = ?,
                 findings_duplicate = ?, errors = ?, message = ?
               WHERE id = ?""",
            (status, _utcnow(), queries, discovered, fetched, accepted, rejected,
             duplicate, errors, message, round_id),
        )
        conn.commit()
        conn.close()

    def finish_run(self, state="Completed", error=None):
        """Mark the whole run finished and record last-success bookkeeping."""
        now = _utcnow()
        fields = {
            "state": state, "phase": "finished", "progress": "done",
            "last_run_finished_at": now, "last_run_state": state,
            "last_error": error,
        }
        if state == "Completed":
            fields["last_success_at"] = now
        self.update_status(**fields)

    def get_recent_runs(self, limit=200):
        """Most recent research_runs rows, newest first."""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT * FROM research_runs ORDER BY id DESC LIMIT ?", (limit,)
        )
        rows = [dict(r) for r in cursor.fetchall()]
        conn.close()
        return rows

    def get_runs_for_run_id(self, run_id):
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT * FROM research_runs WHERE run_id = ? ORDER BY round_number",
            (run_id,),
        )
        rows = [dict(r) for r in cursor.fetchall()]
        conn.close()
        return rows

    def get_daily_history(self, days=14):
        """Aggregate runs per UTC date into dashboard history entries."""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute(
            """SELECT substr(started_at, 1, 10) AS day,
                      COUNT(*) AS rounds,
                      SUM(CASE WHEN status='Completed' THEN 1 ELSE 0 END) AS completed,
                      SUM(CASE WHEN status='Failed' THEN 1 ELSE 0 END) AS failed,
                      SUM(findings_accepted) AS accepted,
                      SUM(sources_fetched) AS fetched,
                      MIN(started_at) AS first_at,
                      MAX(COALESCE(finished_at, started_at)) AS last_at
               FROM research_runs
               GROUP BY day ORDER BY day DESC LIMIT ?""",
            (days,),
        )
        rows = [dict(r) for r in cursor.fetchall()]
        conn.close()
        return rows

    def get_sessions(self, limit=50):
        """Group research_runs into user-facing sessions (one row per run_id).

        Each entry carries start/end time, round counts by outcome, the topics
        searched, and the aggregate result counters the dashboard shows in the
        research-history view.
        """
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT run_id,
                   MIN(started_at) AS started_at,
                   MAX(COALESCE(finished_at, started_at)) AS finished_at,
                   COUNT(*) AS rounds,
                   SUM(CASE WHEN status='Completed' THEN 1 ELSE 0 END) AS completed,
                   SUM(CASE WHEN status='Failed' THEN 1 ELSE 0 END) AS failed,
                   SUM(CASE WHEN status='Stopped' THEN 1 ELSE 0 END) AS stopped,
                   SUM(sources_discovered) AS discovered,
                   SUM(sources_fetched) AS fetched,
                   SUM(findings_accepted) AS accepted,
                   SUM(findings_duplicate) AS duplicate,
                   SUM(errors) AS errors,
                   MAX(trigger) AS trigger,
                   GROUP_CONCAT(DISTINCT topic) AS topics
            FROM research_runs
            GROUP BY run_id
            ORDER BY started_at DESC
            LIMIT ?
            """,
            (limit,),
        )
        rows = [dict(r) for r in cursor.fetchall()]
        conn.close()
        for r in rows:
            accepted = int(r.get("accepted") or 0)
            dup = int(r.get("duplicate") or 0)
            r["saved"] = max(0, accepted - dup)
            rounds = int(r.get("rounds") or 0)
            if int(r.get("failed") or 0) > 0:
                r["state"] = "Failed"
            elif int(r.get("stopped") or 0) > 0:
                r["state"] = "Stopped"
            elif int(r.get("completed") or 0) >= rounds and rounds > 0:
                r["state"] = "Completed"
            else:
                r["state"] = "Running"
        return rows

    def get_last_successful_run(self):
        """Return the most recent Completed research_runs row, if any."""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT * FROM research_runs WHERE status='Completed' "
            "ORDER BY finished_at DESC LIMIT 1"
        )
        row = cursor.fetchone()
        conn.close()
        return dict(row) if row else None

    # ------------------------------------------------------------------ #
    # Weekly trend snapshots (Phase 6)
    # ------------------------------------------------------------------ #
    def save_trend_snapshot(self, rows, source="splice", chart="packs",
                            snapshot_date=None, captured_at=None):
        """Store a dated chart snapshot (idempotent per date+chart).

        ``rows`` are dicts from :func:`app.trends.splice.parse_chart`. Returns the
        number of rows stored. Existing rows for the same date+chart are replaced
        so a re-run never duplicates.
        """
        snapshot_date = snapshot_date or _utcnow()[:10]
        captured_at = captured_at or _utcnow()
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute(
            "DELETE FROM trend_snapshots WHERE source=? AND chart=? AND snapshot_date=?",
            (source, chart, snapshot_date),
        )
        n = 0
        for r in rows or []:
            cursor.execute(
                """INSERT OR REPLACE INTO trend_snapshots
                   (source, chart, snapshot_date, rank, name, creator, samples,
                    presets, direction, delta, score, url, captured_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (source, chart, snapshot_date, int(r.get("rank") or 0),
                 r.get("name") or "", r.get("creator") or "",
                 r.get("samples"), r.get("presets"),
                 r.get("direction") or "same", int(r.get("delta") or 0),
                 int(r.get("score") or 0), r.get("url") or "", captured_at),
            )
            n += 1
        conn.commit()
        conn.close()
        return n

    def get_trend_dates(self, source="splice", chart="packs", limit=8):
        """Distinct snapshot dates for a chart, newest first."""
        conn = self._get_connection()
        cursor = conn.cursor()
        rows = cursor.execute(
            "SELECT DISTINCT snapshot_date FROM trend_snapshots "
            "WHERE source=? AND chart=? ORDER BY snapshot_date DESC LIMIT ?",
            (source, chart, limit),
        ).fetchall()
        conn.close()
        return [r[0] for r in rows]

    def get_trend_rows(self, snapshot_date, source="splice", chart="packs"):
        """Rows for one snapshot date, ordered by rank."""
        conn = self._get_connection()
        cursor = conn.cursor()
        rows = cursor.execute(
            "SELECT * FROM trend_snapshots "
            "WHERE source=? AND chart=? AND snapshot_date=? ORDER BY rank",
            (source, chart, snapshot_date),
        ).fetchall()
        conn.close()
        return [dict(r) for r in rows]

    def get_latest_trends(self, source="splice", chart="packs"):
        """Latest snapshot for a chart plus week-over-week movement.

        Returns ``{"available": bool, "snapshot_date": str|None, "rows": [...]}``
        where each row gains ``prev_rank`` (rank in the previous snapshot, or
        None) and ``wow`` (rank improvement vs the previous snapshot, or None).
        ``available`` is False when no snapshot has ever been captured — the UI
        then shows an explicit "no verified trend data" state.
        """
        dates = self.get_trend_dates(source, chart, limit=2)
        if not dates:
            return {"available": False, "snapshot_date": None, "rows": []}
        latest = dates[0]
        rows = self.get_trend_rows(latest, source, chart)
        prev = self.get_trend_rows(dates[1], source, chart) if len(dates) > 1 else []
        has_previous = len(dates) > 1
        prev_rank = {r["name"]: r["rank"] for r in prev}
        for r in rows:
            pr = prev_rank.get(r["name"])
            r["prev_rank"] = pr
            r["wow"] = (pr - r["rank"]) if pr is not None else None
            # "New entrant" only when we actually have a previous snapshot to
            # compare against — never claim "new" on the very first capture.
            r["is_new"] = bool(has_previous and pr is None)
        return {"available": True, "snapshot_date": latest,
                "has_previous": has_previous, "rows": rows}

