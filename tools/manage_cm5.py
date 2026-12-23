#!/usr/bin/env python3
# =============================================================================
# SYNWAVE - tools/manage_cm5.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""Verifies signed packages, goes back to the previous version and uninstalls what install_cm5.py put on a machine.

    python3 tools/manage_cm5.py verify --packages <folder> --public-key <64 hex digits>     # no root, changes nothing
    sudo python3 tools/manage_cm5.py rollback [--component server|studio] --apply
    sudo python3 tools/manage_cm5.py uninstall [--purge] --apply

Without --apply, rollback and uninstall only print what they would do. Uninstall removes the programs, the own Node.js
and the synwave-* units; settings, certificate, users and state stay unless --purge is given. Nothing outside the folders
and units of SYNWAVE is touched.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

import install_cm5
from install_cm5 import INSTALLED, JOURNAL, REQUIRED, Installer, Refused

SERVICES = ("synwave-update.path", "synwave-web.service", "synwave-server.service", "synwave-update.service")
DROP_INS = "etc/systemd/system/synwave-server.service.d"
PROGRAMS = ("opt/synwave", "var/lib/synwave-update")
# With DynamicUser the state lives in private/ and var/lib/synwave is a link to it.
DATA = ("var/lib/synwave", "var/lib/private/synwave", "etc/synwave")


def machine(root: str) -> Installer:
    options = install_cm5.parser().parse_args(["--packages", ".", "--public-host", "-", "--public-key", "-", "--root", root])
    return Installer(options)


def need_root(installer: Installer) -> None:
    if installer.live and os.geteuid() != 0:
        raise Refused("--apply needs root")


def verify(folder: Path, public_key: str) -> list[str]:
    if not folder.is_dir():
        raise Refused(f"{folder} is not a folder")
    lines = []
    for component in REQUIRED:
        package = install_cm5.read_package(folder, component, public_key)
        lines.append(f"{package['name']}: checksum, signature and content are right")
    return lines


def rollback(installer: Installer, component: str | None, apply: bool) -> list[str]:
    if installer.at(JOURNAL).is_file():
        raise Refused("a cut installation is waiting: run install_cm5.py --apply first")
    known = installer.installed()
    wanted = [component] if component else list(REQUIRED)
    steps = {}
    for name in wanted:
        previous = known.get(name, {}).get("previous")
        if previous and installer.at(f"opt/synwave/releases/{previous['folder']}").is_dir():
            steps[name] = previous
    if not steps:
        raise Refused("there is no previous version to go back to")
    lines = [f"{name}: {known[name]['version']} back to {previous['version']}" for name, previous in steps.items()]
    if not apply:
        return lines
    need_root(installer)
    before = json.loads(json.dumps(known))
    for name, previous in steps.items():
        entry = known[name]
        installer.point(name, previous["folder"])
        known[name] = {**previous, "previous": {"version": entry["version"], "folder": entry["folder"]}}
    # The server is started again only where it is meant to run, also when the current one stopped with an error.
    enabled = not installer.live or install_cm5.run(["systemctl", "is-enabled", "--quiet", "synwave-server.service"]).returncode == 0
    if "server" in steps and enabled:
        installer.restart("synwave-server.service")
        if not installer.healthy(steps["server"]["version"]):
            for name in steps:
                installer.point(name, before[name]["folder"])
            installer.restart("synwave-server.service")
            raise Refused("the previous server does not answer: the current one stays")
    installer.write(installer.at(INSTALLED), json.dumps(known).encode(), 0o644)
    return lines


def owned(installer: Installer) -> list[str]:
    """The unit files of SYNWAVE that are on the machine; a file of another program stops everything."""
    found = []
    for _, place, _ in install_cm5.UNITS:
        path = installer.at(place)
        if not place.startswith("etc/") or not path.is_file():
            continue
        if "SYNWAVE" not in path.read_text(encoding="utf-8", errors="replace").upper():
            raise Refused(f"{path} belongs to something else")
        found.append(place)
    return found


def uninstall(installer: Installer, purge: bool, apply: bool) -> list[str]:
    units = owned(installer)
    prefix = installer.at("opt/synwave")
    if prefix.is_dir() and any(prefix.iterdir()) and not (prefix / ".synwave-install").is_file():
        raise Refused(f"{prefix} holds something the installer did not put there")
    folders = [name for name in PROGRAMS + (DATA if purge else ()) if os.path.lexists(installer.at(name))]
    if not units and not folders:
        raise Refused("SYNWAVE is not installed here")
    lines = [f"stop and disable {name}" for name in SERVICES]
    lines += [f"remove /{place}" for place in units] + [f"remove /{name}" for name in folders]
    if not purge:
        lines.append("keep /etc/synwave (settings, certificate, users file) and /var/lib/synwave (state); --purge removes them")
    if not apply:
        return lines
    need_root(installer)
    for name in SERVICES:
        if f"etc/systemd/system/{name}" in units:
            installer.command(["systemctl", "disable", "--now", name])
    for place in units:
        installer.at(place).unlink()
    drop_ins = installer.at(DROP_INS)
    # A drop-in the owner added keeps its folder.
    if drop_ins.is_dir() and not any(drop_ins.iterdir()):
        drop_ins.rmdir()
    installer.command(["systemctl", "daemon-reload"])
    for name in folders:
        path = installer.at(name)
        if path.is_symlink():
            path.unlink()
        elif path.is_dir():
            shutil.rmtree(path)
    return lines


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify, roll back or uninstall SYNWAVE on a compute module.")
    actions = parser.add_subparsers(dest="action", required=True)
    check = actions.add_parser("verify", help="check signed packages; changes nothing")
    check.add_argument("--packages", required=True)
    check.add_argument("--public-key", required=True)
    back = actions.add_parser("rollback", help="go back to the previous version")
    back.add_argument("--component", choices=sorted(REQUIRED))
    remove = actions.add_parser("uninstall", help="remove what the installer put on the machine")
    remove.add_argument("--purge", action="store_true", help="also remove settings, certificate, users and state")
    for action in (back, remove):
        action.add_argument("--apply", action="store_true", help="do it; without it only the plan is printed")
        action.add_argument("--root", default="/", help="work on this folder instead of the system and run no system command")
    o = parser.parse_args(arguments)
    try:
        if o.action == "verify":
            lines = verify(Path(o.packages), o.public_key)
        elif o.action == "rollback":
            lines = rollback(machine(o.root), o.component, o.apply)
        else:
            lines = uninstall(machine(o.root), o.purge, o.apply)
    except (Refused, OSError) as error:
        print(f"[synwave] ERROR: {error}", file=sys.stderr)
        return 1
    for line in lines:
        print(f"[synwave] {line}")
    if o.action != "verify":
        print("[synwave] done" if o.apply else "[synwave] plan only: nothing was changed (--apply does it)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
