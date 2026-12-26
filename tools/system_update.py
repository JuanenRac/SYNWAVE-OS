#!/usr/bin/env python3
# =============================================================================
# SYNWAVE - tools/system_update.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""Lists or upgrades the Debian packages of the machine when the server asks.

Run by synwave-system-update.service when synwave-system-update.path sees the request. The request comes from a folder the
server writes, so it is read as untrusted: {"action": "list"} or {"action": "upgrade", "digest": <of the list seen>} and
nothing else. It runs "apt-get upgrade --with-new-pkgs": no package is removed, a list that changed since it was seen is
not installed, a new release of the distribution is refused and the machine is never restarted.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

REQUEST = "var/lib/synwave/control/system.json"
REPORT = "var/lib/synwave-control/system.json"
REQUEST_MAX = 1024
LOG_LINES = 200
INST = re.compile(r"^Inst (\S+) (?:\[([^\]]*)\] )?\((\S+) ")
# Never asks, keeps the settings files a person changed, and only says which services would need a restart.
OPTIONS = ["-o", "DPkg::Lock::Timeout=300", "-o", "Dpkg::Options::=--force-confdef", "-o", "Dpkg::Options::=--force-confold"]
UPGRADE = ["upgrade", "--with-new-pkgs"]


def apt(*arguments: str) -> tuple[int, str]:
    environment = {**os.environ, "DEBIAN_FRONTEND": "noninteractive", "NEEDRESTART_MODE": "l", "LC_ALL": "C"}
    try:
        done = subprocess.run(["apt-get", *OPTIONS, *arguments], check=False, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, env=environment, timeout=3000)
    except (OSError, subprocess.TimeoutExpired) as error:
        return 1, str(error)
    return done.returncode, done.stdout.decode("utf-8", "replace")


def parse(simulation: str) -> list[dict]:
    return sorted(({"name": found[1], "from": found[2], "to": found[3]}
                   for line in simulation.splitlines() if (found := INST.match(line))), key=lambda item: item["name"])


def digest_of(packages: list[dict]) -> str:
    return hashlib.sha256("\n".join(f"{p['name']}={p['to']}" for p in packages).encode()).hexdigest() if packages else ""


def major(version: str | None) -> str:
    return (version or "").split(":")[-1].split(".")[0].split("+")[0]


def new_distribution(packages: list[dict]) -> bool:
    """base-files carries the number of the release of Debian."""
    return any(p["name"] == "base-files" and p["from"] and major(p["from"]) != major(p["to"]) for p in packages)


def take(path: Path) -> dict | None:
    """The waiting order, removed before it is done so that it is never done twice; None when there is none to do."""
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
        return None
    if not isinstance(order, dict) or order.get("action") not in ("list", "upgrade"):
        return None
    if order["action"] == "upgrade" and not re.fullmatch(r"[0-9a-f]{64}", str(order.get("digest", ""))):
        return None
    return order


def do(order: dict, run=apt, save=lambda report: None, reboot_marker: Path = Path("/var/run/reboot-required")) -> dict:
    action = order["action"]
    report = {"state": "running", "action": action, "packages": [], "digest": "", "reboot_required": reboot_marker.exists(),
              "blocked": None, "error": None, "log": []}

    def finish(state: str, error: str | None = None, log: str = "") -> dict:
        report.update(state=state, error=error, log=log.splitlines()[-LOG_LINES:], reboot_required=reboot_marker.exists(),
                      finished_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
        save(report)
        return report

    finish("running")
    report["state"] = "running"
    if action == "list":
        code, log = run("update")
        if code != 0:
            return finish("failed", "lists_failed", log)
    code, simulation = run("-s", *UPGRADE)
    if code != 0:
        return finish("failed", "apt_failed", simulation)
    packages = parse(simulation)
    report.update(packages=packages, digest=digest_of(packages), blocked="new_distribution" if new_distribution(packages) else None)
    if action == "list":
        return finish("done")
    if report["blocked"] is not None:
        return finish("failed", "new_distribution")
    if report["digest"] != order["digest"]:
        return finish("failed", "plan_changed")
    report["state"] = "running"
    finish("running")
    code, log = run("-y", *UPGRADE)
    if code != 0:
        return finish("failed", "apt_failed", log)
    report.update(packages=[], digest="")
    return finish("done", log=log)


def main(root: str = "/") -> int:
    base = Path(root)
    order = take(base / REQUEST)
    if order is None:
        print("[synwave] no order to do")
        return 0

    def save(report: dict) -> None:
        target = base / REPORT
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(target.name + ".part")
        part.write_text(json.dumps({"finished_at": "", **report}), encoding="utf-8")
        os.chmod(part, 0o644)
        os.replace(part, target)

    result = do(order, save=save)
    print(f"[synwave] system packages: {result['action']} {result['state']} {result['error'] or ''}")
    return 0 if result["state"] == "done" else 1


if __name__ == "__main__":
    raise SystemExit(main(*sys.argv[1:2]))
