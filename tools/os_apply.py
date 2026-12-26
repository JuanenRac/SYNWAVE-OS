#!/usr/bin/env python3
# =============================================================================
# SYNWAVE - tools/os_apply.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""Puts the units, the web front and the control scripts of one release of SYNWAVE-OS in place.

Run by synwave-os-apply.service, which the update agent starts after it pointed /opt/synwave/os at the release, and again
after it pointed it back. It writes only the files install_cm5.py writes (UNITS), restarts what was running and, when the
server or the web front no longer answer, puts the files it replaced back and ends with an error. Settings, certificate,
users and state are not touched, and nothing here can make the equipment transmit.
"""
from __future__ import annotations

import sys

import install_cm5
from install_cm5 import ANALYZER_UNIT, JOURNAL, PATH_UNITS, UNITS, Refused

SERVICES = ("synwave-server.service", "synwave-web.service", "synwave-analyzer.service")


def server_answers(installer: install_cm5.Installer) -> bool:
    try:
        version = installer.installed()["server"]["version"]
    except KeyError:
        return True
    return installer.healthy(version)


def apply(root: str = "/") -> list[str]:
    options = install_cm5.parser().parse_args(["--packages", ".", "--public-host", "-", "--public-key", "-", "--root", root])
    installer = install_cm5.Installer(options)
    if installer.at(JOURNAL).is_file():
        raise Refused("a cut installation is waiting: run install_cm5.py --apply first")
    installer.effective_web()
    options.node = installer.node()
    with_analyzer = installer.at(ANALYZER_UNIT).is_file()
    wanted, before = [], {}
    for source, place, mode in UNITS:
        if place == ANALYZER_UNIT and not with_analyzer:
            continue
        path = installer.at(place)
        old = path.read_bytes() if path.is_file() else None
        if old is not None and b"SYNWAVE" not in old.upper():
            raise Refused(f"{path} belongs to something else")
        data = installer.unit_text(source)
        if old != data:
            wanted.append((place, data, mode))
            before[place] = (old, mode)
    if not wanted:
        return ["nothing to change"]
    running = [unit for unit in SERVICES if installer.live and installer.unit_is("is-active", unit)]
    watching = [unit for unit in PATH_UNITS if installer.live and installer.unit_is("is-active", unit)]

    def restart() -> None:
        installer.command(["systemctl", "daemon-reload"])
        for unit in [*watching, *running]:
            installer.restart(unit)

    try:
        for place, data, mode in wanted:
            installer.write(installer.at(place), data, mode)
        restart()
        # A watcher this release brings for the first time starts being watched.
        for place, _, _ in wanted:
            if place.endswith(".path") and before[place][0] is None:
                installer.command(["systemctl", "enable", "--now", place.rsplit("/", 1)[1]])
        if "synwave-server.service" in running and not server_answers(installer):
            raise Refused("the server does not answer with the new files")
        if "synwave-web.service" in running and not installer.web_healthy():
            raise Refused("Studio over HTTPS does not answer with the new files")
    except (Refused, OSError) as error:
        for place, (old, mode) in before.items():
            if old is None:
                installer.at(place).unlink(missing_ok=True)
            else:
                installer.write(installer.at(place), old, mode)
        restart()
        raise Refused(f"{error}; the previous files are back") from error
    return [f"written /{place}" for place, _, _ in wanted]


def main(root: str = "/") -> int:
    try:
        for line in apply(root):
            print(f"[synwave] {line}")
    except (Refused, OSError) as error:
        print(f"[synwave] ERROR: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(*sys.argv[1:2]))
