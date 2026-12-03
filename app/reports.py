"""Report generation module for SoundScout AI.

Generates Markdown and HTML reports from research findings stored in the
SQLite database.

Two generations of reports live here:

* the original single-table ``generate_markdown_report`` / ``generate_html_report``
  (kept unchanged for backward compatibility), and
* the structured **daily** and **weekly** reports (Priority 4), which rank the
  best discoveries, split free vs paid, group by resource type and genre, and
  include source URLs and licensing information when it is available.

The output directory is configurable (``reports_dir`` or ``SOUNDSCOUT_REPORTS_DIR``)
so tests never overwrite the real ``reports/`` folder.
"""

import html as _html
import os
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
DEFAULT_REPORTS_DIR = "/opt/soundscout-ai/reports"


def _esc(value):
    """HTML-escape any value (report HTML is built from scraped web text)."""
    return _html.escape("" if value is None else str(value))


class ReportGenerator:
    """Generates Markdown and HTML reports from findings."""

    # Category buckets for the structured daily report.
    SAMPLE_CATEGORIES = {
        "Sample Packs", "Raw Audio Samples", "Analog Bass Samples",
        "Gritty Bass Samples", "Growl Bass", "Wobble Bass",
        "Wet / Unprocessed Sounds",
    }
    PRESET_CATEGORIES = {"Serum Presets", "Synth Presets"}
    PLUGIN_CATEGORIES = {"Plugins"}
    TUTORIAL_CATEGORIES = {"Sound Design Tutorials", "Tutorials"}

    def __init__(self, db_path=None, reports_dir=None):
        from app.database import SoundScoutDB
        self.db = SoundScoutDB(db_path)
        self.reports_dir = (reports_dir
                            or os.environ.get("SOUNDSCOUT_REPORTS_DIR")
                            or DEFAULT_REPORTS_DIR)

    # ------------------------------------------------------------------ #
    # Original single-table reports (unchanged behaviour)
    # ------------------------------------------------------------------ #
    def generate_markdown_report(self, category=None, filename=None):
        """Generate a Markdown report of findings."""
        findings = self.db.get_all_findings(category=category)

        if not filename:
            timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
            category_suffix = "_" + category if category else ""
            filename = "soundscout_report_" + timestamp + category_suffix + ".md"

        filepath = os.path.join(self.reports_dir, filename)

        # Build report text
        lines = []
        lines.append("# SoundScout AI Research Report")
        lines.append("")
        lines.append("*Generated: " + datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC") + "*")
        lines.append("")

        if category:
            lines.append("## Category: " + category)
            lines.append("")

        if not findings:
            lines.append("No findings found.")
            lines.append("")
        else:
            lines.append("## Total Findings: " + str(len(findings)))
            lines.append("")
            lines.append("_Verified = source page was fetched successfully; "
                         "UNVERIFIED = snippet-derived / not fetched._")
            lines.append("")
            # Table header
            lines.append("| Source | Title | Price | Free Status | Relevance | Verified | Date |")
            lines.append("|--------|-------|-------|-------------|-----------|----------|------|")

            for f in findings:
                source = f["source_url"][:50] + "..." if len(f["source_url"]) > 50 else f["source_url"]
                price = f["price"] or "N/A"
                free = f["free_status"] or "unknown"
                rel = "{:.1f}".format(f["relevance_score"]) if f["relevance_score"] else "N/A"
                verified = "yes" if f.get("verified") else "UNVERIFIED"
                date = f["date_discovered"]
                lines.append("| " + source + " | " + f["title"] + " | " + price + " | " + free + " | " + rel + " | " + verified + " | " + date + " |")
            lines.append("")

        # Write to file
        os.makedirs(os.path.dirname(filepath), exist_ok=True)
        with open(filepath, "w") as f:
            f.write("\n".join(lines))

        return filepath

    def generate_html_report(self, category=None, filename=None):
        """Generate an HTML report of findings."""
        findings = self.db.get_all_findings(category=category)

        if not filename:
            timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
            category_suffix = "_" + category if category else ""
            filename = "soundscout_report_" + timestamp + category_suffix + ".html"

        filepath = os.path.join(self.reports_dir, filename)

        # Build table rows
        rows = []
        for f in findings:
            source = f["source_url"][:50] + "..." if len(f["source_url"]) > 50 else f["source_url"]
            price = f["price"] or "N/A"
            free_val = f["free_status"] or "unknown"
            rel = "{:.1f}".format(f["relevance_score"]) if f["relevance_score"] else "N/A"
            date = f["date_discovered"]
            if f.get("verified"):
                verified_cell = '<td class="ok">yes</td>'
            else:
                verified_cell = '<td class="unverified">UNVERIFIED</td>'
            rows.append(
                "<tr>"
                "<td>" + source + "</td>"
                "<td>" + f["title"] + "</td>"
                "<td>" + price + "</td>"
                "<td>" + free_val + "</td>"
                "<td>" + rel + "</td>"
                + verified_cell +
                "<td>" + date + "</td>"
                "</tr>"
            )

        html_content = (
            "<!DOCTYPE html>"
            "<html lang=\"en\">"
            "<head>"
            "<meta charset=\"UTF-8\">"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1.0\">"
            "<title>SoundScout AI Research Report</title>"
            "<style>"
            "body { font-family: Arial, sans-serif; margin: 40px; }"
            "h1 { color: #333 }"
            "table { border-collapse: collapse; width: 100%; margin-top: 20px }"
            "th, td { border: 1px solid #ddd; padding: 8px; text-align: left }"
            "th { background-color: #1a1a2e; color: #e94560 }"
            "tr:nth-child(even) { background-color: #2d3748 }"
            ".ok { color: #43e97b }"
            ".unverified { color: #f0a020; font-weight: bold }"
            "</style>"
            "</head>"
            "<body>"
            "<h1>SoundScout AI Research Report</h1>"
            "<p>Generated: "
            + datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")
            + "</p>"
            "<p>Total Findings: " + str(len(findings)) + "</p>"
        )

        if category:
            html_content += "<h2>Category: " + category + "</h2>"

        if not findings:
            html_content += "<p>No findings found.</p>"
        else:
            html_content += (
                "<table>"
                "<thead>"
                "<tr>"
                "<th>Source</th>"
                "<th>Title</th>"
                "<th>Price</th>"
                "<th>Free Status</th>"
                "<th>Relevance</th>"
                "<th>Verified</th>"
                "<th>Date Discovered</th>"
                "</tr>"
                "</thead>"
                "<tbody>"
                + "".join(rows)
                + "</tbody>"
                + "</table>"
            )

        html_content += (
            "<p><a href=\"/\">Back to Dashboard</a></p>"
            "</body>"
            "</html>"
        )

        with open(filepath, "w") as f:
            f.write(html_content)

        return filepath

    # ------------------------------------------------------------------ #
    # Priority 4: structured daily / weekly reports
    # ------------------------------------------------------------------ #
    def _genre_names(self):
        try:
            from app.research.topics import list_genres
            return set(list_genres())
        except Exception:  # noqa: BLE001 - fall back to the known genres
            return {"UK Garage", "UK Bass", "Dubstep", "Riddim", "Trap", "Baile Funk"}

    def _resource_bucket(self, category):
        cat = category or "general"
        if cat in self.SAMPLE_CATEGORIES:
            return "Sample packs"
        if cat in self.PRESET_CATEGORIES:
            return "Synth / Serum presets"
        if cat in self.PLUGIN_CATEGORIES:
            return "Plugins"
        if cat in self.TUTORIAL_CATEGORIES:
            return "Tutorials"
        return None

    @staticmethod
    def _rel(f):
        score = f.get("relevance_score")
        return "{:.1f}".format(score) if score else "N/A"

    @staticmethod
    def _ist_day_bounds(day):
        """UTC text bounds [start, end) covering the given IST calendar day."""
        d = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=IST)
        start = d.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        end = (d + timedelta(days=1)).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        return start, end

    def _summarise(self, findings):
        free = sum(1 for f in findings if (f.get("free_status") or "").lower() == "free")
        verified = sum(1 for f in findings if f.get("verified"))
        return {
            "total": len(findings),
            "free": free,
            "paid": sum(1 for f in findings
                        if (f.get("free_status") or "").lower() in ("paid", "freemium")),
            "verified": verified,
        }

    def _sections(self, findings, top_n):
        """Return an ordered list of ``(heading, [findings])`` for the report."""
        genres = self._genre_names()
        best = sorted(findings, key=lambda f: (f.get("relevance_score") or 0), reverse=True)
        sections = [("Best discoveries", best[:top_n])]

        free = [f for f in findings if (f.get("free_status") or "").lower() == "free"]
        paid = [f for f in findings if (f.get("free_status") or "").lower() in ("paid", "freemium")]
        sections.append(("Free resources", free))
        sections.append(("Paid / freemium resources", paid))

        for bucket in ("Sample packs", "Synth / Serum presets", "Plugins", "Tutorials"):
            items = [f for f in findings if self._resource_bucket(f.get("category")) == bucket]
            sections.append((bucket, items))

        by_genre = {}
        for f in findings:
            if (f.get("category") or "") in genres:
                by_genre.setdefault(f["category"], []).append(f)
        for genre in sorted(by_genre):
            sections.append((f"Genre: {genre}", by_genre[genre]))

        return [(h, items) for h, items in sections if items]

    @staticmethod
    def _tags_str(f):
        tags = f.get("tags") or ""
        if isinstance(tags, (list, tuple)):
            tags = ", ".join(str(t) for t in tags)
        return tags

    def _md_item(self, f):
        bits = ["- **{title}**".format(title=f.get("title", ""))]
        if f.get("category"):
            bits.append(str(f["category"]))
        if f.get("genre"):
            bits.append(f"genre {f['genre']}")
        if f.get("sound_category"):
            bits.append(str(f["sound_category"]))
        if self._tags_str(f):
            bits.append("tags: " + self._tags_str(f))
        bits.append(f"rel {self._rel(f)}")
        if f.get("quality_score"):
            bits.append("quality {:.1f}".format(float(f["quality_score"])))
        bits.append(f.get("free_status") or "unknown")
        bits.append(f.get("price") or "N/A")
        if f.get("license"):
            bits.append("licence: " + str(f["license"]))
        if f.get("commercial_use") and f["commercial_use"] != "unknown":
            bits.append("commercial use: " + str(f["commercial_use"]))
        if f.get("royalty_free") and f["royalty_free"] != "unknown":
            bits.append("royalty-free: " + str(f["royalty_free"]))
        bits.append(str(f.get("source_url", "")))
        return " — ".join(bits)

    def _render(self, md_path, html_path, title, subtitle, summary, sections, findings):
        # ---- Markdown ----
        md = [f"# {title}", "", f"*{subtitle}*", "",
              (f"**{summary['total']} findings** — "
               f"{summary['free']} free, {summary['paid']} paid/freemium, "
               f"{summary['verified']} verified."), ""]
        for heading, items in sections:
            md.append(f"## {heading}")
            md += [self._md_item(f) for f in items]
            md.append("")
        md.append("## Full ranked list")
        md.append("")
        md.append("| # | Title | Category | Genre | Sound | Tags | Price | Free | Rel | Qual | Verified | License | Source | Date |")
        md.append("|---|-------|----------|-------|-------|------|-------|------|-----|------|----------|---------|--------|------|")
        for i, f in enumerate(findings, 1):
            md.append("| {n} | {t} | {c} | {g} | {sc} | {tg} | {p} | {fr} | {rel} | {q} | {v} | {lic} | {s} | {d} |".format(
                n=i, t=f.get("title", ""), c=f.get("category", ""),
                g=f.get("genre") or "—", sc=f.get("sound_category") or "—",
                tg=self._tags_str(f) or "—",
                p=f.get("price") or "N/A", fr=f.get("free_status") or "unknown",
                rel=self._rel(f),
                q=("{:.1f}".format(float(f["quality_score"])) if f.get("quality_score") else "—"),
                v="yes" if f.get("verified") else "UNVERIFIED",
                lic=f.get("license") or "—", s=f.get("source_url", ""),
                d=f.get("date_discovered", "")))
        os.makedirs(os.path.dirname(md_path), exist_ok=True)
        with open(md_path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(md) + "\n")

        # ---- HTML ----
        rows = []
        for i, f in enumerate(findings, 1):
            rows.append(
                "<tr><td>{n}</td><td>{t}</td><td>{c}</td><td>{g}</td><td>{sc}</td>"
                "<td>{tg}</td><td>{p}</td><td>{fr}</td><td>{rel}</td><td>{q}</td>"
                "<td>{v}</td><td>{lic}</td>"
                "<td><a href=\"{s}\">{s}</a></td><td>{d}</td></tr>".format(
                    n=i, t=_esc(f.get("title")), c=_esc(f.get("category")),
                    g=_esc(f.get("genre") or "—"), sc=_esc(f.get("sound_category") or "—"),
                    tg=_esc(self._tags_str(f) or "—"),
                    p=_esc(f.get("price") or "N/A"), fr=_esc(f.get("free_status") or "unknown"),
                    rel=self._rel(f),
                    q=("{:.1f}".format(float(f["quality_score"])) if f.get("quality_score") else "—"),
                    v="yes" if f.get("verified") else "UNVERIFIED",
                    lic=_esc(f.get("license") or "—"), s=_esc(f.get("source_url")),
                    d=_esc(f.get("date_discovered"))))
        body = [f"<h1>{_esc(title)}</h1>", f"<p><em>{_esc(subtitle)}</em></p>",
                (f"<p><strong>{summary['total']} findings</strong> — {summary['free']} free, "
                 f"{summary['paid']} paid/freemium, {summary['verified']} verified.</p>")]
        for heading, items in sections:
            body.append(f"<h2>{_esc(heading)}</h2><ul>")
            for f in items:
                body.append("<li><strong>{t}</strong> — {c} — rel {rel} — {fr} — "
                            "<a href=\"{s}\">{s}</a></li>".format(
                                t=_esc(f.get("title")), c=_esc(f.get("category")),
                                rel=self._rel(f), fr=_esc(f.get("free_status") or "unknown"),
                                s=_esc(f.get("source_url"))))
            body.append("</ul>")
        body.append("<h2>Full ranked list</h2><table border=1 cellpadding=4 "
                    "style='border-collapse:collapse'>"
                    "<thead><tr><th>#</th><th>Title</th><th>Category</th><th>Genre</th>"
                    "<th>Sound</th><th>Tags</th><th>Price</th>"
                    "<th>Free</th><th>Rel</th><th>Qual</th><th>Verified</th>"
                    "<th>License</th><th>Source</th><th>Date</th></tr></thead><tbody>")
        body += rows
        body.append("</tbody></table><p><a href=\"/\">Back to Dashboard</a></p>")
        html_doc = ("<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"UTF-8\">"
                    "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1.0\">"
                    f"<title>{_esc(title)}</title></head><body>" + "".join(body)
                    + "</body></html>")
        with open(html_path, "w", encoding="utf-8") as fh:
            fh.write(html_doc)
        return md_path, html_path

    def generate_daily_report(self, day=None, filename=None, top_n=10):
        """Structured daily report for an IST calendar day (default: today IST)."""
        day = day or datetime.now(IST).strftime("%Y-%m-%d")
        start, end = self._ist_day_bounds(day)
        findings = self.db.get_findings_between(start, end)
        summary = self._summarise(findings)
        sections = self._sections(findings, top_n)
        title = f"SoundScout AI — Daily Report ({day} IST)"
        subtitle = f"Generated {datetime.now(IST).strftime('%Y-%m-%d %H:%M:%S IST')}"
        md_path = os.path.join(self.reports_dir, filename or f"soundscout_daily_{day}.md")
        html_path = os.path.join(self.reports_dir, (filename[:-3] + ".html")
                                 if filename and filename.endswith(".md")
                                 else f"soundscout_daily_{day}.html")
        return self._render(md_path, html_path, title, subtitle, summary, sections, findings)

    def generate_weekly_report(self, end_day=None, days=7, filename=None, top_n=15):
        """Structured weekly report covering the last ``days`` IST days (inclusive)."""
        end_day = end_day or datetime.now(IST).strftime("%Y-%m-%d")
        end_dt = datetime.strptime(end_day, "%Y-%m-%d")
        start_day = (end_dt - timedelta(days=days - 1)).strftime("%Y-%m-%d")
        start, _ = self._ist_day_bounds(start_day)
        _, end = self._ist_day_bounds(end_day)
        findings = self.db.get_findings_between(start, end)
        summary = self._summarise(findings)
        sections = self._sections(findings, top_n)
        title = f"SoundScout AI — Weekly Report ({start_day} → {end_day} IST)"
        subtitle = f"Generated {datetime.now(IST).strftime('%Y-%m-%d %H:%M:%S IST')}"
        md_path = os.path.join(self.reports_dir,
                               filename or f"soundscout_weekly_{end_day}.md")
        html_path = os.path.join(self.reports_dir,
                                 (filename[:-3] + ".html")
                                 if filename and filename.endswith(".md")
                                 else f"soundscout_weekly_{end_day}.html")
        return self._render(md_path, html_path, title, subtitle, summary, sections, findings)
