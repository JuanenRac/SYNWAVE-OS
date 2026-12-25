#!/usr/bin/env python3
# =============================================================================
# SYNWAVE - tools/synwave_control.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""Does the one thing the server may ask of the machine besides an update: switch the RF analyzer (simulation) on or off.

Run by synwave-control.service when synwave-control.path sees the request. The request says only {"on": true|false}; it
comes from a folder the server writes, so it is read as untrusted: no link is followed and nothing else is taken from it.
The result is written where the server reads it. Nothing here makes the equipment transmit.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import manage_cm5
from install_cm5 import Refused

REQUEST = "var/lib/synwave/control/analyzer.json"
REPORT = "var/lib/synwave-control/report.json"
REQUEST_MAX = 1024


def take(path: Path) -> bool | None:
    """The waiting order, removed before it is done so that it is never done twice; None when there is none to do."""
    # The folder belongs to the server: a link in its place would let it name a file of somewhere else.
    if path.parent.is_symlink() or not os.path.lexists(path):
        return None
    try:
        handle = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
        with open(handle, "rb") as stream:
            data = stream.read(REQUEST_MAX + 1)
    except OSError:
        data = b""
    path.unlink()
    try:
        order = json.loads(data) if len(data) <= REQUEST_MAX else None
    except ValueError:
        order = None
    on = order.get("on") if isinstance(order, dict) else None
    return on if isinstance(on, bool) else None


def main(root: str = "/") -> int:
    installer = manage_cm5.machine(root)
    on = take(installer.at(REQUEST))
    if on is None:
        print("[synwave] no order to do")
        return 0
    try:
        for line in manage_cm5.analyzer(installer, on, True):
            print(f"[synwave] {line}")
        ok = True
    except (Refused, OSError, ValueError, KeyError) as error:
        print(f"[synwave] ERROR: {error}", file=sys.stderr)
        ok = False
    report = {"on": on, "ok": ok, "finished_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    installer.write(installer.at(REPORT), (json.dumps(report) + "\n").encode(), 0o644)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(*sys.argv[1:2]))
