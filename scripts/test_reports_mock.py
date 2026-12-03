#!/usr/bin/env python3
"""Safe smoke test for the SoundScout AI report generator.

Inserts MOCK sample-pack research findings into an ISOLATED temporary
SQLite database (never the production soundscout.db) and generates a
sample Markdown + HTML report into the reports/ output directory.

No live web research, no network, no changes to server config or cron.
"""

import os
import sys
import tempfile

# Make the project importable when run directly.
PROJECT_ROOT = "/opt/soundscout-ai"
sys.path.insert(0, PROJECT_ROOT)

from app.database import SoundScoutDB
from app.reports import ReportGenerator

# --- Mock sample-pack research data (clearly synthetic) ---------------------
MOCK_FINDINGS = [
    dict(
        source_url="https://example.com/mock/uk-bass-vol1",
        title="MOCK UK Bass Vol. 1 Sample Pack",
        description="Synthetic test data: 24-bit UK bass one-shots and loops.",
        price="£19.99",
        free_status="paid",
        relevance_score=9.2,
        category="UK Bass",
    ),
    dict(
        source_url="https://example.com/mock/uk-garage-bundle",
        title="MOCK UK Garage Bundle (2GB)",
        description="Synthetic test data: shuffled drums, sub bass, vocal chops.",
        price="Free",
        free_status="free",
        relevance_score=8.7,
        category="UK Garage",
    ),
    dict(
        source_url="https://example.com/mock/serum-riddim-presets",
        title="MOCK Serum Riddim Preset Bank",
        description="Synthetic test data: 60 growls, wubs and screeches for Xfer Serum.",
        price="$29.00",
        free_status="paid",
        relevance_score=8.1,
        category="Synth Presets",
    ),
    dict(
        source_url="https://example.com/mock/dubstep-wobbles",
        title="MOCK Dubstep Wobble Stems",
        description="Synthetic test data: tempo-synced wobble bass stems.",
        price="$0.00",
        free_status="free",
        relevance_score=7.4,
        category="Dubstep",
    ),
    dict(
        source_url="https://example.com/mock/bass-plugin-frees",
        title="MOCK Free Bass Plugin Roundup",
        description="Synthetic test data: roundup of freeware bass VSTs.",
        price="Free",
        free_status="free",
        relevance_score=6.9,
        category="Plugins",
    ),
    dict(
        source_url="https://example.com/mock/sound-design-101",
        title="MOCK Sound Design 101 Tutorial",
        description="Synthetic test data: beginner tutorial on bass sound design.",
        price="N/A",
        free_status="unknown",
        relevance_score=5.5,
        category="Tutorials",
    ),
]


def main():
    tmp_db = os.path.join(tempfile.mkdtemp(prefix="soundscout_mock_"), "mock.db")
    print(f"[mock] Using isolated test DB: {tmp_db}")

    db = SoundScoutDB(tmp_db)
    inserted = 0
    for f in MOCK_FINDINGS:
        if db.insert_finding(**f):
            inserted += 1
    print(f"[mock] Inserted {inserted}/{len(MOCK_FINDINGS)} mock findings")
    print(f"[mock] DB count: {db.count_findings()}")

    gen = ReportGenerator(db_path=tmp_db)

    md_path = gen.generate_markdown_report(
        category=None, filename="sample_report_mock.md"
    )
    html_path = gen.generate_html_report(
        category=None, filename="sample_report_mock.html"
    )

    for label, path in (("Markdown", md_path), ("HTML", html_path)):
        exists = os.path.isfile(path)
        size = os.path.getsize(path) if exists else 0
        print(f"[mock] {label} report -> {path} (exists={exists}, {size} bytes)")

    # Cleanup the temporary DB directory (reports are kept).
    import shutil
    shutil.rmtree(os.path.dirname(tmp_db), ignore_errors=True)
    print("[mock] Cleaned up temporary test DB")
    print("[mock] DONE")


if __name__ == "__main__":
    main()
