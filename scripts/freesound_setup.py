#!/usr/bin/env python
"""Configure the Freesound API key for SoundScout AI.

Subcommands
    status     show whether a key is set (and its length) -- never the value
    set-key    hidden prompt -> validate -> live test -> atomic .env write (0600)
    test       run one live search through the client

The key is never accepted on the command line and never printed. Run `set-key`
in your own shell.
"""

from __future__ import annotations

import argparse
import getpass
import os
import re
import sys
import tempfile

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

ENV_PATH = os.path.join(PROJECT_ROOT, ".env")
ENV_KEY = "FREESOUND_API_KEY"


def read_env(path=ENV_PATH):
    values = {}
    try:
        for line in open(path):
            line = line.rstrip("\n")
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                values[k.strip()] = v
    except OSError:
        pass
    return values


def write_env_key(key, value, path=ENV_PATH):
    """Atomic, mode-600 rewrite that preserves every other line."""
    lines, replaced = [], False
    try:
        lines = open(path).read().splitlines()
    except OSError:
        lines = []
    out = []
    for line in lines:
        if line.split("=", 1)[0].strip() == key:
            out.append("%s=%s" % (key, value))
            replaced = True
        else:
            out.append(line)
    if not replaced:
        out.append("%s=%s" % (key, value))
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path) or ".", prefix=".env.")
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write("\n".join(out) + "\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def cmd_status(_args):
    key = read_env().get(ENV_KEY, "")
    if key:
        print("%s: set (%d chars)" % (ENV_KEY, len(key)))
    else:
        print("%s: NOT set" % ENV_KEY)
        print("Run: python scripts/freesound_setup.py set-key")
    return 0


def cmd_set_key(_args):
    print("Paste your Freesound API key at the hidden prompt.")
    print("Get one free at https://freesound.org/apiv2/apply/")
    key = getpass.getpass("freesound api key: ").strip()
    if not re.fullmatch(r"[A-Za-z0-9]{20,64}", key):
        print("That does not look like a Freesound key (expect 20-64 alphanumerics).")
        return 1
    os.environ[ENV_KEY] = key
    from app.freesound import FreesoundClient, FreesoundError
    try:
        results = FreesoundClient(key=key).search("kick", limit=1)
    except FreesoundError as exc:
        print("Key rejected: %s" % exc)
        return 1
    write_env_key(ENV_KEY, key)
    print("Saved to .env (mode 0600). Live test returned %d result(s)." % len(results))
    return 0


def cmd_test(_args):
    from app.freesound import FreesoundClient, FreesoundError
    client = FreesoundClient()
    if not client.configured:
        print("No key configured. Run: python scripts/freesound_setup.py set-key")
        return 2
    try:
        results = client.search("uk garage bass", limit=3)
    except FreesoundError as exc:
        print("Search failed: %s" % exc)
        return 1
    print("OK - %d result(s); key never printed." % len(results))
    for r in results:
        print("  %s | %ss | %s" % (r["name"][:40], r["duration"], r["license"]))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Freesound API key setup")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status", help="show whether a key is set")
    sub.add_parser("set-key", help="prompt for and save the key")
    sub.add_parser("test", help="run a live search")
    args = parser.parse_args(argv)
    handlers = {"status": cmd_status, "set-key": cmd_set_key, "test": cmd_test}
    return handlers[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
