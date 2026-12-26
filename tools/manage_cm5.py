#!/usr/bin/env python3
# =============================================================================
# SYNWAVE - tools/manage_cm5.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""Verifies signed packages, goes back to the previous version and uninstalls what install_cm5.py put on a machine.

    python3 tools/manage_cm5.py verify --packages <folder> --public-key <64 hex digits>     # no root, changes nothing
    python3 tools/manage_cm5.py fingerprint                                                 # no root, changes nothing
    sudo python3 tools/manage_cm5.py rollback [--component server|studio|analyzer] --apply
    sudo python3 tools/manage_cm5.py prune --apply                                           # old releases
    sudo python3 tools/manage_cm5.py analyzer off|on --apply                                 # the RF analyzer (simulation)
    sudo python3 tools/manage_cm5.py updates off|on --apply                                  # the update agent
    sudo python3 tools/manage_cm5.py onair|broadcastd|supervisor off|on --apply              # BROADCAST and CONTROL
    sudo python3 tools/manage_cm5.py uninstall [--purge] --apply

Without --apply, rollback, prune, analyzer, updates and uninstall only print what they would do. Uninstall removes the programs, the own Node.js
and the synwave-* units; settings, certificate, users and state stay unless --purge is given. Nothing outside the folders
and units of SYNWAVE is touched.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import ssl
import sys
from pathlib import Path

import air_cm5
import install_cm5
import system_cm5
from install_cm5 import (AGENT_SETTINGS, ANALYZER_OFF, ANALYZER_UNIT, ANALYZER_URL, COMPONENTS, INSTALLED, JOURNAL,
                         REQUIRED, UPDATES_OFF, Installer, Refused)

SERVICES = ("synwave-update.path", "synwave-web.service", "synwave-server.service", "synwave-update.service",
            "synwave-analyzer.service", "synwave-control.path", "synwave-control.service", "synwave-os-apply.service",
            "synwave-system-update.path", "synwave-system-update.service")
DROP_INS = "etc/systemd/system/synwave-server.service.d"
PROGRAMS = ("opt/synwave", "var/lib/synwave-update", "var/lib/synwave-control")
# With DynamicUser the state lives in private/ and var/lib/synwave is a link to it.
DATA = ("var/lib/synwave", "var/lib/private/synwave", "var/lib/synwave-analyzer", "var/lib/private/synwave-analyzer",
        "etc/synwave", *air_cm5.DATA)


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
    for component in [*REQUIRED, *(["analyzer"] if install_cm5.wheels(folder) else [])]:
        package = install_cm5.read_package(folder, component, public_key)
        lines.append(f"{package['name']}: checksum, signature and content are right")
    return lines


def served_certificate(host: str, port: int) -> bytes | None:
    """What synwave-web presents on this computer; None when nothing answers."""
    try:
        return install_cm5.certificate_der(ssl.get_server_certificate((host, port), timeout=3).encode("ascii"))
    except OSError:
        return None


def fingerprint(installer: Installer) -> list[str]:
    certificate = installer.at(install_cm5.CERTIFICATE)
    if not certificate.is_file():
        raise Refused(f"there is no certificate in /{install_cm5.CERTIFICATE}: is SYNWAVE installed?")
    der = install_cm5.certificate_der(certificate.read_bytes())
    host = installer.web_setting("SYNWAVE_WEB_HOST") or "127.0.0.1"
    port_text = installer.web_setting("SYNWAVE_WEB_PORT") or ""
    port = int(port_text) if port_text.isdecimal() else install_cm5.HTTPS_PORT
    note = "read from the certificate file"
    if installer.live:
        served = served_certificate("127.0.0.1" if host == "0.0.0.0" else host, port)
        if served is None:
            note += "; synwave-web does not answer now"
        elif served != der:
            raise Refused("synwave-web presents another certificate than the file holds: "
                          "sudo systemctl restart synwave-web, then ask again")
        else:
            note = "the one synwave-web presents now"
    lines = [f"certificate fingerprint (SHA-256), {note}:"]
    lines += [f"  {line}" for line in install_cm5.fingerprint_lines(der)]
    if host.startswith("127."):
        lines.append("HTTPS listens on this computer only: a screen on the network needs --https-bind (see docs/INSTALL.md)")
    else:
        lines.append(f"address for the screen: https://<address of this machine>:{port}")
    return lines


def rollback(installer: Installer, component: str | None, apply: bool) -> list[str]:
    if installer.at(JOURNAL).is_file():
        raise Refused("a cut installation is waiting: run install_cm5.py --apply first")
    known = installer.installed()
    wanted = [component] if component else list(COMPONENTS)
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
    if "analyzer" in steps and not installer.at(ANALYZER_OFF).exists():
        installer.analyzer = True
        installer.start_analyzer(steps["analyzer"]["version"], asked=False)
    if "server" in steps and installer.at(install_cm5.STATE_COPY).is_dir():
        lines.append(f"the state was not changed; its copy from before an upgrade is in /{install_cm5.STATE_COPY}")
    return lines


def prune(installer: Installer, apply: bool) -> list[str]:
    """Removes the releases that nothing can go back to: of each installed part, the version in use and the one before stay,
    and so does whatever a link under /opt/synwave points at. A folder of a part that is not in the list of installed
    versions is left alone."""
    if installer.at(JOURNAL).is_file():
        raise Refused("a cut installation is waiting: run install_cm5.py --apply first")
    known = installer.installed()
    releases = installer.at("opt/synwave/releases")
    if not known or not releases.is_dir():
        raise Refused("SYNWAVE is not installed here")
    kept = set()
    for entry in known.values():
        kept.update(part["folder"] for part in (entry, entry.get("previous")) if part)
    for folder, folders, files in os.walk(installer.at("opt/synwave")):
        for name in folders + files:
            path = os.path.join(folder, name)
            if os.path.islink(path):
                kept.add(os.path.basename(os.path.normpath(os.readlink(path))))
    old = []
    for path in sorted(releases.iterdir()):
        part = re.fullmatch(r"([a-z][a-z-]*?)-\d+(\.\d+){2,3}", path.name)
        if part and part.group(1) in known and path.name not in kept and path.is_dir() and not path.is_symlink():
            old.append(path)
    if not old:
        return ["there is no old release to remove"]
    size = sum(item.lstat().st_size for path in old for item in path.rglob("*") if item.is_file() and not item.is_symlink())
    lines = [f"remove /opt/synwave/releases/{path.name}" for path in old]
    lines.append(f"{len(old)} old releases, {size / 1e6:.1f} MB")
    if not apply:
        return lines
    need_root(installer)
    for path in old:
        shutil.rmtree(path)
    return lines


def analyzer(installer: Installer, on: bool, apply: bool) -> list[str]:
    """Switches the RF analyzer of this machine off or on again. An upgrade keeps what was chosen here."""
    version = installer.installed().get("analyzer", {}).get("version")
    if version is None or not installer.at(ANALYZER_UNIT).is_file():
        raise Refused("the RF analyzer is not installed here")
    lines = (["enable and start synwave-analyzer (IN SIMULATION)", "point the server at it"] if on else
             ["stop and disable synwave-analyzer; upgrades keep it off", "the server stops asking it"])
    if not apply:
        return lines
    need_root(installer)
    path = installer.at("etc/synwave/synwave.env")
    text = path.read_text(encoding="utf-8")
    if on:
        installer.at(ANALYZER_OFF).unlink(missing_ok=True)
        installer.analyzer = True
        found = re.search(r"^SYNWAVE_ANALYZER_URL=(.*)$", text, flags=re.MULTILINE)
        if found is None:
            text = text + ("" if not text or text.endswith("\n") else "\n") + f"SYNWAVE_ANALYZER_URL={ANALYZER_URL}\n"
        elif not found.group(1).strip():
            text = text[:found.start()] + f"SYNWAVE_ANALYZER_URL={ANALYZER_URL}" + text[found.end():]
        installer.start_analyzer(version)
    else:
        installer.write(installer.at(ANALYZER_OFF), b"switched off with manage_cm5.py analyzer off\n", 0o644)
        installer.command(["systemctl", "disable", "--now", "synwave-analyzer.service"])
        # The address of another analyzer stays.
        text = re.sub(rf"^SYNWAVE_ANALYZER_URL={re.escape(ANALYZER_URL)}$", "SYNWAVE_ANALYZER_URL=", text, flags=re.MULTILINE)
    installer.write(path, text.encode(), 0o644)
    if installer.live and install_cm5.run(["systemctl", "is-active", "--quiet", "synwave-server.service"]).returncode == 0:
        installer.restart("synwave-server.service")
    return lines


def updates(installer: Installer, on: bool, apply: bool) -> list[str]:
    """Lets the update agent install, or not. An upgrade keeps what was chosen here. Whether the server takes packages at
    all is chosen by an administrator in Studio."""
    if not installer.at(AGENT_SETTINGS).is_file():
        raise Refused("SYNWAVE is not installed here")
    lines = (["let the update agent install signed releases"] if on else
             ["the update agent installs nothing; upgrades keep it off"])
    if not apply:
        return lines
    need_root(installer)
    if on:
        installer.at(UPDATES_OFF).unlink(missing_ok=True)
        installer.update_agent(True)
        installer.watch_requests()
    else:
        installer.write(installer.at(UPDATES_OFF), b"switched off with manage_cm5.py updates off\n", 0o644)
        installer.update_agent(False)
    return lines


def stations(installer: Installer, on: bool, apply: bool) -> list[str]:
    """Switches the DAB+ stations service (encoder and multiplexer of SYNWAVE-MUX) on or off, also for the next starts
    of the machine. An update keeps what was chosen here. It has no radio output."""
    if not installer.at(STATIONS_UNIT).is_file():
        raise Refused("the DAB+ stations service is not installed here")
    lines = ["enable and start synwave-stations (encoder and multiplexer, no radio output)" if on else
             "stop and disable synwave-stations; updates keep it off"]
    if not apply:
        return lines
    need_root(installer)
    installer.command(["systemctl", "enable" if on else "disable", "--now", "synwave-stations.service"])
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


# What the one command adds for the DAB+ chain, outside the units of this repository (/opt/synwave goes with the rest).
STATIONS_UNIT = "etc/systemd/system/synwave-stations.service"
STATIONS_DROP_IN = f"{DROP_INS}/stations.conf"
TOOLS_COMMAND = "usr/local/bin/synwave-tools"


def dab_files(installer: Installer) -> list[str]:
    """The files of the DAB+ chain on this machine that carry the name of SYNWAVE."""
    return [place for place in (STATIONS_UNIT, STATIONS_DROP_IN, TOOLS_COMMAND)
            if installer.at(place).is_file() and "synwave" in installer.at(place).read_text(encoding="utf-8", errors="replace").lower()]


def uninstall(installer: Installer, purge: bool, apply: bool) -> list[str]:
    units = owned(installer)
    prefix = installer.at("opt/synwave")
    if prefix.is_dir() and any(prefix.iterdir()) and not (prefix / ".synwave-install").is_file():
        raise Refused(f"{prefix} holds something the installer did not put there")
    folders = [name for name in PROGRAMS + (DATA if purge else ()) if os.path.lexists(installer.at(name))]
    if not units and not folders:
        raise Refused("SYNWAVE is not installed here")
    users = purge and system_cm5.fixed_users(installer)
    lines = system_cm5.remove_all(installer, purge, False)
    extra = dab_files(installer) + air_cm5.present(installer)
    if STATIONS_UNIT in extra:
        lines.append("stop and disable synwave-stations.service (DAB+ stations; its stations and saved multiplexes stay)")
    lines += [f"stop and disable {name}" for name in SERVICES]
    air = [name for name in air_cm5.SERVICES if f"etc/systemd/system/{name}" in extra]
    lines += [f"stop and disable {name}" for name in air]
    lines += [f"remove /{place}" for place in extra]
    lines += [f"remove /{place}" for place in units] + [f"remove /{name}" for name in folders]
    if not purge:
        lines.append("keep /etc/synwave (settings, certificate, users file) and /var/lib/synwave (state); --purge removes them")
    if users:
        lines.append("remove the users synwave-server and synwave-web")
    if not apply:
        return lines
    need_root(installer)
    system_cm5.remove_all(installer, purge, True)
    for name in SERVICES:
        if f"etc/systemd/system/{name}" in units:
            installer.command(["systemctl", "disable", "--now", name])
    if STATIONS_UNIT in extra:
        installer.command(["systemctl", "disable", "--now", "synwave-stations.service"])
    for name in air:
        installer.command(["systemctl", "disable", "--now", name])
    for place in [*units, *extra]:
        installer.at(place).unlink()
    drop_ins = installer.at(DROP_INS)
    # A drop-in the owner added keeps its folder.
    if drop_ins.is_dir() and not any(drop_ins.iterdir()):
        drop_ins.rmdir()
    installer.command(["systemctl", "daemon-reload"])
    # Only now: a user with a running process cannot be removed.
    if users:
        system_cm5.remove_users(installer)
    if purge and installer.live and system_cm5.quiet(installer, ["getent", "group", air_cm5.GROUP]):
        installer.command(["groupdel", air_cm5.GROUP])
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
    show = actions.add_parser("fingerprint", help="show the SHA-256 of the certificate a screen is paired with")
    show.add_argument("--root", default="/", help="read this folder instead of the system")
    back = actions.add_parser("rollback", help="go back to the previous version")
    back.add_argument("--component", choices=sorted(COMPONENTS))
    old = actions.add_parser("prune", help="remove the releases that nothing can go back to")
    switch = actions.add_parser("analyzer", help="switch the RF analyzer (simulation) off or on again")
    switch.add_argument("state", choices=("off", "on"))
    agent = actions.add_parser("updates", help="let the update agent install, or not")
    agent.add_argument("state", choices=("off", "on"))
    dab = actions.add_parser("stations", help="switch the DAB+ stations service (encoder and multiplexer) on or off")
    dab.add_argument("state", choices=("off", "on"))
    air = actions.add_parser("onair", help="switch the files shared with synwave-fm (SYNWAVE-BROADCAST) on or off")
    air.add_argument("state", choices=("off", "on"))
    air.add_argument("--program", help="the synwave-fm program to install")
    edi = actions.add_parser("broadcastd", help="switch synwave-broadcastd (SYNWAVE-BROADCAST) on or off")
    edi.add_argument("state", choices=("off", "on"))
    edi.add_argument("--program", help="the synwave-broadcastd program to install")
    boss = actions.add_parser("supervisor", help="switch the simulated supervisor of SYNWAVE-CONTROL on or off")
    boss.add_argument("state", choices=("off", "on"))
    boss.add_argument("--program", help="the synwave-supervisor-sim program to install")
    boss.add_argument("--limits", help="limits of the transmitter of this unit")
    boss.add_argument("--reference-limits", help="limits of the time without reference")
    boss.add_argument("--require-first-reference", action="store_true",
                      help="no order to transmit until a reference was seen once")
    remove = actions.add_parser("uninstall", help="remove what the installer put on the machine")
    remove.add_argument("--purge", action="store_true", help="also remove settings, certificate, users and state")
    for action in (back, old, remove, switch, agent, dab, air, edi, boss):
        action.add_argument("--apply", action="store_true", help="do it; without it only the plan is printed")
        action.add_argument("--root", default="/", help="work on this folder instead of the system and run no system command")
    o = parser.parse_args(arguments)
    try:
        if o.action == "verify":
            lines = verify(Path(o.packages), o.public_key)
        elif o.action == "fingerprint":
            lines = fingerprint(machine(o.root))
        elif o.action == "rollback":
            lines = rollback(machine(o.root), o.component, o.apply)
        elif o.action == "prune":
            lines = prune(machine(o.root), o.apply)
        elif o.action == "analyzer":
            lines = analyzer(machine(o.root), o.state == "on", o.apply)
        elif o.action == "updates":
            lines = updates(machine(o.root), o.state == "on", o.apply)
        elif o.action == "stations":
            lines = stations(machine(o.root), o.state == "on", o.apply)
        elif o.action == "onair":
            lines = air_cm5.onair(machine(o.root), o.state == "on", o.apply, o.program)
        elif o.action == "broadcastd":
            lines = air_cm5.broadcastd(machine(o.root), o.state == "on", o.apply, o.program)
        elif o.action == "supervisor":
            lines = air_cm5.supervisor(machine(o.root), o.state == "on", o.apply, o.program, o.limits, o.reference_limits,
                                       o.require_first_reference)
        else:
            lines = uninstall(machine(o.root), o.purge, o.apply)
    except (Refused, OSError) as error:
        print(f"[synwave] ERROR: {error}", file=sys.stderr)
        return 1
    for line in lines:
        print(f"[synwave] {line}")
    if o.action in ("rollback", "prune", "analyzer", "updates", "stations", "onair", "broadcastd", "supervisor", "uninstall"):
        print("[synwave] done" if o.apply else "[synwave] plan only: nothing was changed (--apply does it)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
