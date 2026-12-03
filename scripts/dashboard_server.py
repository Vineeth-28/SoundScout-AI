#!/usr/bin/env python3
"""Serve the SoundScout AI dashboard.

Runs the existing Flask app from ``app/main.py`` with debug disabled. It binds
to loopback (``DASHBOARD_HOST``, default ``127.0.0.1``) so the only way in is
through Caddy's HTTPS reverse proxy; the admin UI is never exposed directly on
the public interface. Managed by the ``soundscout-dashboard`` systemd unit.
Port is configurable via ``DASHBOARD_PORT`` (default 80).
"""

import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

from app.main import app  # noqa: E402

if __name__ == "__main__":
    port = int(os.environ.get("DASHBOARD_PORT", "80"))
    host = os.environ.get("DASHBOARD_HOST", "127.0.0.1")
    app.run(host=host, port=port, debug=False, threaded=True)
