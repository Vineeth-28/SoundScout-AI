"""Pytest configuration.

Ensures the project root is importable so tests can `import app...`, and points
the weekly budget store at a throwaway temp file so no test can ever write the
real ``data/budget.json`` (or read live spend).
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Test isolation for the weekly API budget guard (never touch real state).
os.environ.setdefault(
    "SOUNDSCOUT_BUDGET_FILE",
    os.path.join(tempfile.mkdtemp(prefix="ss_test_budget_"), "budget.json"),
)

# Never let tests hit the network: the radar refresh (SearXNG + page fetches) is
# a best-effort side effect of the daily/weekly jobs and must stay offline here.
os.environ.setdefault("SOUNDSCOUT_RADAR_DISABLE", "1")
