"""Sample-pack intelligence + weekly sound trends (Phase 6).

* :mod:`app.trends.splice` - official Splice chart collector (dated snapshots).
"""

from .splice import CHARTS, collect, parse_chart, trend_score  # noqa: F401

__all__ = ["CHARTS", "collect", "parse_chart", "trend_score"]
