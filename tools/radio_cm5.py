#!/usr/bin/env python3
# =============================================================================
# SYNWAVE - tools/radio_cm5.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""Installs the programs of SYNWAVE-BROADCAST and SYNWAVE-CONTROL from their signed packages, switches their services
on, and goes back. update_cm5.py runs it; SYNWAVE has to be installed already (install_cm5.py).

    python3 tools/radio_cm5.py install --packages <folder> --public-key <64 hex digits>          # plan only
    sudo python3 tools/radio_cm5.py install --packages <folder> --public-key <...> --apply
    sudo python3 tools/radio_cm5.py rollback --apply

A package is synwave-<broadcast|control>-X.Y.Z.tgz with its .sha256 and .sig. The first time a part is installed its
services are enabled and started: synwave-fm and synwave-broadcastd (BROADCAST), synwave-supervisor (CONTROL). Later
runs keep what was switched off with manage_cm5.py (onair, broadcastd, supervisor) off. A part whose services do not
stay up, or after which the server does not answer, is taken back as it was.

None of them can make the equipment transmit or move anything: synwave-fm works on a simulated signal with every part
off, synwave-broadcastd has no output as written and only listens on this computer, and the supervisor is the SIMULATED
one, which never takes arming from the server. Without limits of the unit it uses the invented ones of its package.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import sys
import time
import urllib.request
from pathlib import Path

import air_cm5
import install_cm5
import manage_cm5
from install_cm5 import Installer, Refused

RECORD = "var/lib/synwave-update/radio.json"
RELEASES = "opt/synwave/releases"
# part: {file of the package: (place on the machine, mode)}
PROGRAMS = {
    "broadcast": {"synwave-fm": (air_cm5.FM_PROGRAM, 0o755), "synwave-broadcastd": (air_cm5.BROADCASTD_PROGRAM, 0o755)},
    "control": {"synwave-supervisor-sim": (air_cm5.SUPERVISOR_PROGRAM, 0o755),
                "limits.example.cfg": (air_cm5.EXAMPLE_LIMITS, 0o644)},
}
# part: (unit, drop-in of the server that says it is switched on, a file that appears once the program runs, and the
# settings of the owner that name that file, "" for a program whose file does not depend on settings)
SWITCHES = {
    "broadcast": (("synwave-fm.service", air_cm5.ONAIR_DROP_IN, f"{air_cm5.SHARED}/fm_status.json", air_cm5.FM_SETTINGS),
                  ("synwave-broadcastd.service", air_cm5.BROADCASTD_DROP_IN, f"{air_cm5.SHARED}/broadcast_status.json",
                   air_cm5.BROADCASTD_SETTINGS)),
    "control": (("synwave-supervisor.service", air_cm5.SUPERVISOR_DROP_IN, air_cm5.SOCKET.lstrip("/"), ""),),
}
SWITCH_ON = {"synwave-fm.service": air_cm5.onair, "synwave-broadcastd.service": air_cm5.broadcastd,
             "synwave-supervisor.service": lambda installer, on, apply: air_cm5.supervisor(installer, on, apply, example=True)}
# The files a part may write, all put back when it fails.
TOUCHED = {
    "broadcast": (air_cm5.FM_PROGRAM, air_cm5.FM_UNIT, air_cm5.FM_SETTINGS, air_cm5.ONAIR_DROP_IN, air_cm5.ONAIR_ENV,
                  air_cm5.BROADCASTD_PROGRAM, air_cm5.BROADCASTD_UNIT, air_cm5.BROADCASTD_SETTINGS,
                  air_cm5.BROADCASTD_DROP_IN, air_cm5.BROADCASTD_ENV),
    "control": (air_cm5.SUPERVISOR_PROGRAM, air_cm5.EXAMPLE_LIMITS, air_cm5.SUPERVISOR_UNIT, air_cm5.SUPERVISOR_ENV,
                air_cm5.SUPERVISOR_DROP_IN),
}
NAME = re.compile(r"synwave-(broadcast|control)-((?:[0-9]{1,6}\.){2,3}[0-9]{1,6})\.tgz")


def say(text: str) -> None:
    print(f"[synwave] {text}", flush=True)


def read_part(folder: Path, part: str, public_key: str) -> dict | None:
    """The newest package of one part, fully checked; None when the folder has none."""
    found = [(match.group(2), path) for path in folder.iterdir() if (match := NAME.fullmatch(path.name)) and match.group(1) == part]
    if not found:
        return None
    version, path = max(found, key=lambda item: install_cm5.version_key(item[0]))
    for suffix in (".sha256", ".sig"):
        if not path.with_name(path.name + suffix).is_file():
            raise Refused(f"{path.name}{suffix} is missing: sign the package first")
    archive = path.read_bytes()
    digest = hashlib.sha256(archive).hexdigest()
    if path.with_name(path.name + ".sha256").read_text(encoding="ascii", errors="replace").split()[:1] != [digest]:
        raise Refused(f"{path.name} does not match its .sha256")
    signature = path.with_name(path.name + ".sig").read_text(encoding="ascii", errors="replace").strip()
    if not re.fullmatch(r"[0-9a-f]{128}", signature) or not install_cm5.signature_ok(
            public_key, f"synwave-pkg/1|{part}|{version}|{digest}".encode(), bytes.fromhex(signature)):
        raise Refused(f"the signature of {path.name} is not right")
    files = dict(install_cm5.members(archive))
    for wanted in (*PROGRAMS[part], "VERSION"):
        if wanted not in files:
            raise Refused(f"{path.name} lacks {wanted}")
    if files["VERSION"].decode("ascii", errors="replace").strip() != version:
        raise Refused(f"{path.name}: VERSION does not fit the name")
    return {"part": part, "version": version, "name": path.name, "files": files}


def arm64(data: bytes) -> bool:
    """An ELF program for 64 bit ARM."""
    return data[:5] == b"\x7fELF\x02" and data[18:20] == b"\xb7\x00"


def check_processor(installer: Installer, package: dict) -> None:
    if not installer.live or platform.machine() != "aarch64":
        return
    for name, (_, mode) in PROGRAMS[package["part"]].items():
        if mode == 0o755 and not arm64(package["files"][name]):
            raise Refused(f"{package['name']}: {name} is not a program for ARM64")


def record(installer: Installer) -> dict:
    try:
        return json.loads(installer.at(RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def plan(installer: Installer, package: dict, known: dict) -> list[str]:
    part = package["part"]
    before = known.get(part)
    lines = [f"{part} {package['version']} from {package['name']} (signature and checksum verified)"]
    for unit, drop_in, _, _ in SWITCHES[part]:
        if before and not installer.at(drop_in).is_file():
            lines.append(f"{unit} stays switched off (manage_cm5.py)")
        else:
            lines.append(f"enable and start {unit}")
    if part == "control" and not installer.at(air_cm5.LIMITS).is_file():
        lines.append("no limits of this unit: the SIMULATED supervisor uses the invented example of its package")
    return lines


# ---------------------------------------------------------------- the machine
def quiet_run(installer: Installer, *command: str) -> str:
    if not installer.live:
        return ""
    return install_cm5.run(list(command)).stdout.decode(errors="replace").strip()


def unit_state(installer: Installer, unit: str) -> tuple[bool, bool]:
    if not installer.live:
        return False, False
    enabled, active = (install_cm5.run(["systemctl", verb, "--quiet", unit]).returncode == 0
                       for verb in ("is-enabled", "is-active"))
    return enabled, active


def healthy(installer: Installer, unit: str, proof: str | None) -> None:
    """The unit runs, its file is there when one is expected, and it has not been started again by itself a few seconds
    later."""
    if not installer.live:
        return
    for _ in range(20):
        if unit_state(installer, unit)[1] and (proof is None or installer.at(proof).exists()):
            break
        time.sleep(1)
    else:
        raise Refused(f"{unit} does not run: see journalctl -u {unit}")
    time.sleep(6)
    if not unit_state(installer, unit)[1] or quiet_run(installer, "systemctl", "show", "-p", "NRestarts", "--value", unit) != "0":
        raise Refused(f"{unit} does not stay up: see journalctl -u {unit}")


def server_answers(installer: Installer) -> None:
    """The server with its installed version; what it says about the readings is not looked at."""
    version = installer.installed().get("server", {}).get("version")
    for _ in range(30):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{install_cm5.SERVER_PORT}/api/health", timeout=2) as answer:
                if json.load(answer).get("version") == version:
                    return
        except (OSError, ValueError):
            pass
        time.sleep(1)
    raise Refused("the server does not answer: see journalctl -u synwave-server")


# ---------------------------------------------------------------- apply
def snapshot(installer: Installer, part: str) -> dict:
    files = {}
    for place in TOUCHED[part]:
        path = installer.at(place)
        files[place] = (path.read_bytes(), path.stat().st_mode & 0o777) if path.is_file() else None
    units = {unit: unit_state(installer, unit) for unit, *_ in SWITCHES[part]}
    return {"files": files, "units": units, "server": unit_state(installer, "synwave-server.service")[1]}


def restore(installer: Installer, part: str, before: dict) -> None:
    for unit, *_ in SWITCHES[part]:
        quiet_run(installer, "systemctl", "disable", "--now", unit)
    for place, kept in before["files"].items():
        if kept is None:
            installer.at(place).unlink(missing_ok=True)
        else:
            installer.write(installer.at(place), *kept)
    installer.command(["systemctl", "daemon-reload"])
    for unit, (enabled, active) in before["units"].items():
        if enabled:
            installer.command(["systemctl", "enable", unit])
        if active:
            installer.restart(unit)
    if before["server"]:
        installer.restart("synwave-server.service")


def place(installer: Installer, part: str, folder: str) -> None:
    """Copies the files of a kept release to their places, each in one step, also under a running program."""
    for name, (target, mode) in PROGRAMS[part].items():
        installer.write(installer.at(target), installer.at(f"{RELEASES}/{folder}/{name}").read_bytes(), mode)


def bring_up(installer: Installer, part: str, known: bool) -> None:
    """Starts what is switched on with the new files; a part new to the machine is switched on."""
    for unit, drop_in, proof, settings in SWITCHES[part]:
        switched_on = installer.at(drop_in).is_file()
        if known and not switched_on:
            say(f"{unit} stays switched off (manage_cm5.py)")
            continue
        # Settings the owner may have changed need not name the file: it is then only looked at whether it runs.
        expected = None if settings and installer.at(settings).is_file() else proof
        if installer.live and expected and settings:
            installer.at(expected).unlink(missing_ok=True)
        if switched_on:
            installer.command(["systemctl", "enable", unit])
            installer.restart(unit)
        else:
            SWITCH_ON[unit](installer, True, True)
        healthy(installer, unit, expected)


def transaction(installer: Installer, part: str, folder: str, known: bool) -> None:
    """The files of `folder` in use and the services up, or everything as it was."""
    before = snapshot(installer, part)
    try:
        place(installer, part, folder)
        bring_up(installer, part, known)
        if installer.live and before["server"]:
            server_answers(installer)
    except (Refused, OSError):
        restore(installer, part, before)
        raise


def save_record(installer: Installer, known: dict) -> None:
    installer.write(installer.at(RECORD), json.dumps(known).encode(), 0o644)


def remove_old(installer: Installer, part: str, entry: dict) -> None:
    """Of each part the release in use and the one before stay."""
    kept = {entry["folder"], entry.get("previous", {}).get("folder")}
    for folder in installer.at(RELEASES).glob(f"{part}-*"):
        if folder.name not in kept and folder.is_dir():
            shutil.rmtree(folder, ignore_errors=True)


def install_part(installer: Installer, package: dict) -> None:
    part, version = package["part"], package["version"]
    known = record(installer)
    before = known.get(part)
    folder = f"{part}-{version}"
    target = installer.at(f"{RELEASES}/{folder}")
    fresh = not target.is_dir()
    for name in (*PROGRAMS[part], "VERSION"):
        installer.write(target / name, package["files"][name], PROGRAMS[part].get(name, ("", 0o644))[1])
    try:
        transaction(installer, part, folder, before is not None)
    except (Refused, OSError):
        if fresh:
            shutil.rmtree(target, ignore_errors=True)
        raise
    entry = {"version": version, "folder": folder}
    previous = before if before and before["version"] != version else (before or {}).get("previous")
    if previous:
        entry["previous"] = {"version": previous["version"], "folder": previous["folder"]}
    known[part] = entry
    save_record(installer, known)
    remove_old(installer, part, entry)


def install(installer: Installer, folder: Path, public_key: str, apply: bool, downgrade: bool = False) -> int:
    """Each part on its own: one that cannot be installed is said and leaves the other."""
    if apply:
        os.umask(0o022)
        if installer.live and os.geteuid() != 0:
            raise Refused("--apply needs root")
        if not installer.at("etc/systemd/system/synwave-server.service").is_file():
            raise Refused("SYNWAVE is not installed here")
    failed = []
    for part in PROGRAMS:
        try:
            package = read_part(folder, part, public_key)
            if package is None:
                continue
            check_processor(installer, package)
            known = record(installer)
            before = known.get(part)
            if before and install_cm5.version_key(package["version"]) < install_cm5.version_key(before["version"]) and not downgrade:
                raise Refused(f"{before['version']} is installed; {package['version']} is older (--downgrade)")
            for line in plan(installer, package, known):
                say(line)
            if apply:
                install_part(installer, package)
                say(f"{part} {package['version']} installed")
        except (Refused, OSError) as error:
            say(f"FAIL {part}: {error}" + (" (it is as it was before)" if apply else ""))
            failed.append(part)
    if not apply:
        say("plan only: nothing was changed (--apply installs)")
    return 1 if failed else 0


def rollback(installer: Installer, apply: bool) -> int:
    """Each part that has a release before goes back to it. 3: there is nothing to go back to."""
    if apply and installer.live and os.geteuid() != 0:
        raise Refused("--apply needs root")
    known = record(installer)
    steps = {part: entry for part, entry in known.items()
             if part in PROGRAMS and entry.get("previous") and installer.at(f"{RELEASES}/{entry['previous']['folder']}").is_dir()}
    if not steps:
        say("BROADCAST and CONTROL have no previous version to go back to")
        return 3
    failed = 0
    for part, entry in steps.items():
        previous = entry["previous"]
        say(f"{part}: {entry['version']} back to {previous['version']}")
        if not apply:
            continue
        try:
            transaction(installer, part, previous["folder"], True)
        except (Refused, OSError) as error:
            say(f"FAIL {part}: {error} (version {entry['version']} stays)")
            failed = 1
            continue
        known[part] = {**previous, "previous": {"version": entry["version"], "folder": entry["folder"]}}
        save_record(installer, known)
    return failed


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Install the programs of SYNWAVE-BROADCAST and SYNWAVE-CONTROL from signed packages.")
    actions = parser.add_subparsers(dest="action", required=True)
    add = actions.add_parser("install", help="install or update from the packages of a folder")
    add.add_argument("--packages", required=True)
    add.add_argument("--public-key", required=True)
    add.add_argument("--downgrade", action="store_true", help="allow an older version than the installed one")
    back = actions.add_parser("rollback", help="go back to the version before")
    for action in (add, back):
        action.add_argument("--apply", action="store_true", help="do it; without it only the plan is printed")
        action.add_argument("--root", default="/", help="work on this folder instead of the system and run no system command")
    o = parser.parse_args(arguments)
    try:
        installer = manage_cm5.machine(o.root)
        if o.action == "rollback":
            return rollback(installer, o.apply)
        if not Path(o.packages).is_dir():
            raise Refused(f"{o.packages} is not a folder")
        return install(installer, Path(o.packages), o.public_key, o.apply, o.downgrade)
    except (Refused, OSError) as error:
        print(f"[synwave] ERROR: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
