#!/usr/bin/env python3
# =============================================================================
# SYNWAVE - tools/air_cm5.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""The parts beside the server, switched by manage_cm5.py (and by radio_cm5.py, which installs their programs).

"onair": the files that the server shares with synwave-fm of SYNWAVE-BROADCAST (the order of a warning and the figures).
"broadcastd": synwave-broadcastd of SYNWAVE-BROADCAST, the input supervision and switching of EDI. It has no output as written.
"supervisor": the SIMULATED supervisor of SYNWAVE-CONTROL, with its limits and, when asked, the strict reference option.
The programs come from radio_cm5.py or are built by the operator and given with --program. Nothing here arms, activates or
transmits: the supervisor never gets --socket-arm and the server keeps SYNWAVE_ARM_ENABLED as it is in synwave.env.
"""
from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

from install_cm5 import Installer, Refused
from system_cm5 import quiet

SHARED = "var/lib/synwave-air"
GROUP = "synwave-air"
DROP_INS = "etc/systemd/system/synwave-server.service.d"
ONAIR_DROP_IN = f"{DROP_INS}/onair.conf"
ONAIR_ENV = "etc/synwave/onair.env"
FM_UNIT = "etc/systemd/system/synwave-fm.service"
FM_PROGRAM = "opt/synwave/broadcast/synwave-fm"
FM_SETTINGS = "etc/synwave/fm.conf"
SUPERVISOR_DROP_IN = f"{DROP_INS}/supervisor.conf"
SUPERVISOR_ENV = "etc/synwave/supervisor.env"
SUPERVISOR_UNIT = "etc/systemd/system/synwave-supervisor.service"
SUPERVISOR_PROGRAM = "opt/synwave/control/synwave-supervisor-sim"
LIMITS = "etc/synwave/supervisor/limits.cfg"
REFERENCE_LIMITS = "etc/synwave/supervisor/reference.cfg"
# The invented values that come with the programs, for the simulated supervisor only. Never written to LIMITS.
EXAMPLE_LIMITS = "etc/synwave/supervisor/limits.example.cfg"
SOCKET = "/run/synwave-supervisor/supervisor.sock"
BROADCASTD_DROP_IN = f"{DROP_INS}/broadcastd.conf"
BROADCASTD_ENV = "etc/synwave/broadcastd.env"
BROADCASTD_UNIT = "etc/systemd/system/synwave-broadcastd.service"
BROADCASTD_PROGRAM = "opt/synwave/broadcast/synwave-broadcastd"
BROADCASTD_SETTINGS = "etc/synwave/broadcastd.conf"
SERVICES = ("synwave-fm.service", "synwave-broadcastd.service", "synwave-supervisor.service")
# What an uninstall removes beside the units of the installer; the settings stay in /etc/synwave until --purge.
FILES = (FM_UNIT, BROADCASTD_UNIT, SUPERVISOR_UNIT, ONAIR_DROP_IN, BROADCASTD_DROP_IN, SUPERVISOR_DROP_IN)
DATA = (SHARED, "var/lib/synwave-supervisor", "var/lib/private/synwave-supervisor")
MARK = "# Written by SYNWAVE (tools/manage_cm5.py).\n"
HARDENING = """NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
CapabilityBoundingSet=
MemoryMax=256M
"""

FM_DEFAULTS = f"""# SYNWAVE: settings of synwave-fm (SYNWAVE-BROADCAST), all parts off. See docs/FM.md of that repository.
mpx_measure = off
uecp = off
rds_ps = SYNWAVE
# The warning over the RDS data: set on to use the order the server writes.
ews = off
ews_file = /{SHARED}/warning
status_file = /{SHARED}/fm_status.json
"""


# Both inputs listen on this computer only and there is no output: nothing leaves the machine until the owner writes one.
BROADCASTD_DEFAULTS = f"""# SYNWAVE: settings of synwave-broadcastd (SYNWAVE-BROADCAST). See docs/RUNNING.md of that repository.
primary = tcp:127.0.0.1:9301
backup = udp:127.0.0.1:9302
input_retry = on
status_file = /{SHARED}/broadcast_status.json
"""


def present(installer: Installer) -> list[str]:
    """The files of these parts on this machine."""
    return [place for place in FILES if installer.at(place).is_file()]


def _need_server(installer: Installer) -> None:
    if not installer.at("etc/systemd/system/synwave-server.service").is_file():
        raise Refused("SYNWAVE is not installed here")


def _need_root(installer: Installer, apply: bool) -> None:
    if apply and installer.live and os.geteuid() != 0:
        raise Refused("--apply needs root")


def _source(path: str, what: str) -> bytes:
    found = Path(path)
    if not found.is_file():
        raise Refused(f"{what}: {path} is not a file")
    return found.read_bytes()


def _restart_server(installer: Installer) -> None:
    installer.command(["systemctl", "daemon-reload"])
    if installer.live and not quiet(installer, ["systemctl", "is-active", "--quiet", "synwave-server.service"]):
        return
    installer.restart("synwave-server.service")


def _shared_folder(installer: Installer) -> None:
    """The group and the folder the server and the programs of SYNWAVE-BROADCAST share."""
    if not quiet(installer, ["getent", "group", GROUP]):
        installer.command(["groupadd", "--system", GROUP])
    shared = installer.at(SHARED)
    shared.mkdir(parents=True, exist_ok=True)
    if installer.live:
        shutil.chown(shared, "root", GROUP)
    os.chmod(shared, 0o2775)


def onair(installer: Installer, on: bool, apply: bool, program: str | None = None) -> list[str]:
    _need_server(installer)
    _need_root(installer, apply)
    if not on:
        if not installer.at(ONAIR_DROP_IN).is_file():
            raise Refused("the files of the broadcast side are not switched on")
        lines = ["stop and disable synwave-fm", "the server writes no order of a warning and reads no figures of synwave-fm"]
        if not apply:
            return lines
        if installer.at(FM_UNIT).is_file():
            installer.command(["systemctl", "disable", "--now", "synwave-fm.service"])
        for place in (ONAIR_DROP_IN, ONAIR_ENV):
            installer.at(place).unlink(missing_ok=True)
        _restart_server(installer)
        return lines
    binary = None if program is None else _source(program, "synwave-fm")
    have = binary is not None or installer.at(FM_PROGRAM).is_file()
    lines = [f"create the group {GROUP} and the folder /{SHARED} that the server and synwave-fm share",
             f"the server writes the order of a warning to /{SHARED}/warning and reads /{SHARED}/fm_status.json",
             f"write /{FM_SETTINGS} with every part off, unless there is one",
             "enable and start synwave-fm (SIMULATED signal, no radio output)" if have else
             "synwave-fm is not here: build SYNWAVE-BROADCAST (cargo build --release) and give --program target/release/synwave-fm"]
    if not apply:
        return lines
    _shared_folder(installer)
    if not installer.at(FM_SETTINGS).is_file():
        installer.write(installer.at(FM_SETTINGS), FM_DEFAULTS.encode(), 0o644)
    # An EnvironmentFile of a drop-in is read after synwave.env, so these lines win over empty ones there.
    installer.write(installer.at(ONAIR_ENV), (f"{MARK}SYNWAVE_EWS_FILE=/{SHARED}/warning\n"
                                              f"SYNWAVE_BROADCAST_STATUS_FILE=/{SHARED}/fm_status.json\n").encode(), 0o644)
    installer.write(installer.at(ONAIR_DROP_IN), (f"{MARK}[Service]\nSupplementaryGroups={GROUP}\nReadWritePaths=/{SHARED}\n"
                                                  f"EnvironmentFile=/{ONAIR_ENV}\n").encode(), 0o644)
    if binary is not None:
        installer.write(installer.at(FM_PROGRAM), binary, 0o755)
    installer.write(installer.at(FM_UNIT), (
        f"{MARK}[Unit]\nDescription=SYNWAVE FM measurements and RDS data (synwave-fm, simulated signal)\n\n"
        f"[Service]\nDynamicUser=yes\nSupplementaryGroups={GROUP}\nReadWritePaths=/{SHARED}\nUMask=0022\n"
        f"ExecStart=/{FM_PROGRAM} --config /{FM_SETTINGS}\nRestart=on-failure\nRestartSec=5\n{HARDENING}\n"
        "[Install]\nWantedBy=multi-user.target\n").encode(), 0o644)
    _restart_server(installer)
    if have:
        installer.command(["systemctl", "enable", "synwave-fm.service"])
        installer.command(["systemctl", "restart", "synwave-fm.service"])
    return lines


def broadcastd(installer: Installer, on: bool, apply: bool, program: str | None = None) -> list[str]:
    _need_server(installer)
    _need_root(installer, apply)
    if not on:
        if not installer.at(BROADCASTD_DROP_IN).is_file():
            raise Refused("synwave-broadcastd is not switched on")
        lines = ["stop and disable synwave-broadcastd", "the server reads no figures of synwave-broadcastd"]
        if not apply:
            return lines
        if installer.at(BROADCASTD_UNIT).is_file():
            installer.command(["systemctl", "disable", "--now", "synwave-broadcastd.service"])
        for place in (BROADCASTD_DROP_IN, BROADCASTD_ENV):
            installer.at(place).unlink(missing_ok=True)
        _restart_server(installer)
        return lines
    binary = None if program is None else _source(program, "synwave-broadcastd")
    if binary is None and not installer.at(BROADCASTD_PROGRAM).is_file():
        raise Refused("synwave-broadcastd is not here: build SYNWAVE-BROADCAST (cargo build --release) and give --program")
    lines = [f"write /{BROADCASTD_SETTINGS} (inputs on this computer only, no output), unless there is one",
             "enable and start synwave-broadcastd (supervises and switches EDI; no radio output)",
             "the server reads its figures"]
    if not apply:
        return lines
    _shared_folder(installer)
    if not installer.at(BROADCASTD_SETTINGS).is_file():
        installer.write(installer.at(BROADCASTD_SETTINGS), BROADCASTD_DEFAULTS.encode(), 0o644)
    if binary is not None:
        installer.write(installer.at(BROADCASTD_PROGRAM), binary, 0o755)
    installer.write(installer.at(BROADCASTD_ENV),
                    f"{MARK}SYNWAVE_BROADCASTD_STATUS_FILE=/{SHARED}/broadcast_status.json\n".encode(), 0o644)
    installer.write(installer.at(BROADCASTD_DROP_IN),
                    f"{MARK}[Service]\nSupplementaryGroups={GROUP}\nEnvironmentFile=/{BROADCASTD_ENV}\n".encode(), 0o644)
    installer.write(installer.at(BROADCASTD_UNIT), (
        f"{MARK}[Unit]\nDescription=SYNWAVE input supervision and switching (synwave-broadcastd)\n\n"
        f"[Service]\nDynamicUser=yes\nSupplementaryGroups={GROUP}\nReadWritePaths=/{SHARED}\nUMask=0022\n"
        f"ExecStart=/{BROADCASTD_PROGRAM} --config /{BROADCASTD_SETTINGS}\nRestart=on-failure\nRestartSec=5\n{HARDENING}\n"
        "[Install]\nWantedBy=multi-user.target\n").encode(), 0o644)
    _restart_server(installer)
    installer.command(["systemctl", "enable", "synwave-broadcastd.service"])
    installer.command(["systemctl", "restart", "synwave-broadcastd.service"])
    return lines


def supervisor(installer: Installer, on: bool, apply: bool, program: str | None = None, limits: str | None = None,
               reference_limits: str | None = None, require_first_reference: bool = False, example: bool = False) -> list[str]:
    """`example`: without limits of the unit, the invented ones that came with the program are used (simulation only)."""
    _need_server(installer)
    _need_root(installer, apply)
    if not on:
        if not installer.at(SUPERVISOR_DROP_IN).is_file():
            raise Refused("the supervisor is not switched on")
        lines = ["stop and disable synwave-supervisor", "the server goes back to its own simulator"]
        if not apply:
            return lines
        installer.command(["systemctl", "disable", "--now", "synwave-supervisor.service"])
        for place in (SUPERVISOR_DROP_IN, SUPERVISOR_ENV):
            installer.at(place).unlink(missing_ok=True)
        _restart_server(installer)
        return lines
    binary = None if program is None else _source(program, "supervisor")
    if binary is None and not installer.at(SUPERVISOR_PROGRAM).is_file():
        raise Refused("the supervisor is not here: build SYNWAVE-CONTROL (cmake, target synwave-supervisor-sim) and give --program")
    given = {LIMITS: limits, REFERENCE_LIMITS: reference_limits}
    texts = {place: _source(path, "limits") for place, path in given.items() if path is not None}
    used = LIMITS
    if LIMITS not in texts and not installer.at(LIMITS).is_file():
        if not (example and installer.at(EXAMPLE_LIMITS).is_file()):
            raise Refused("give the limits of this unit with --limits FILE: none are assumed")
        used = EXAMPLE_LIMITS
    counted = REFERENCE_LIMITS in texts or installer.at(REFERENCE_LIMITS).is_file()
    lines = ["enable and start synwave-supervisor (SIMULATED, arming and activating from the server not accepted)",
             f"the server takes the state of the transmitter and the mute from it ({SOCKET})",
             "count the time without reference with the given limits" if counted else
             "no limits of the reference given (--reference-limits): the time without reference is not counted",
             "no order to transmit until a reference was seen once" if require_first_reference else
             "the strict reference option is off (--require-first-reference switches it on)"]
    if not apply:
        return lines
    for place, text in texts.items():
        installer.write(installer.at(place), text, 0o644)
    if binary is not None:
        installer.write(installer.at(SUPERVISOR_PROGRAM), binary, 0o755)
    words = [f"/{SUPERVISOR_PROGRAM}", f"/{used}", SOCKET, "/var/lib/synwave-supervisor"]
    if counted:
        words += ["--reference-limits", f"/{REFERENCE_LIMITS}"]
    if require_first_reference:
        words.append("--require-first-reference")
    # The socket is for one user only, so the supervisor runs as the user of the server. It ends at the end of its input:
    # the input is a pipe that stays open.
    installer.write(installer.at(SUPERVISOR_UNIT), (
        f"{MARK}[Unit]\nDescription=SYNWAVE supervisor (SIMULATED)\nBefore=synwave-server.service\n\n"
        "[Service]\nDynamicUser=yes\nUser=synwave-server\nRuntimeDirectory=synwave-supervisor\n"
        f"StateDirectory=synwave-supervisor\nExecStart=/bin/sh -c 'tail -f /dev/null | exec {' '.join(words)}'\n"
        f"Restart=on-failure\nRestartSec=5\n{HARDENING}\n[Install]\nWantedBy=multi-user.target\n").encode(), 0o644)
    installer.write(installer.at(SUPERVISOR_ENV), (f"{MARK}SYNWAVE_BACKEND=supervisor\n"
                                                   f"SYNWAVE_SUPERVISOR_SOCKET={SOCKET}\n").encode(), 0o644)
    installer.write(installer.at(SUPERVISOR_DROP_IN), f"{MARK}[Service]\nEnvironmentFile=/{SUPERVISOR_ENV}\n".encode(), 0o644)
    installer.command(["systemctl", "daemon-reload"])
    installer.command(["systemctl", "enable", "synwave-supervisor.service"])
    installer.command(["systemctl", "restart", "synwave-supervisor.service"])
    _restart_server(installer)
    return lines


def state(at) -> list[str]:
    """What is switched on, for the report of the machine. `at` turns a path of the system into the one to read."""
    found = [f"on air files for synwave-fm: {'on' if at(ONAIR_DROP_IN).is_file() else 'off'}",
             f"synwave-broadcastd: {'on' if at(BROADCASTD_DROP_IN).is_file() else 'off'}",
             f"supervisor (simulated): {'on' if at(SUPERVISOR_DROP_IN).is_file() else 'off'}"]
    if at(SUPERVISOR_UNIT).is_file():
        text = at(SUPERVISOR_UNIT).read_text(encoding="utf-8", errors="replace")
        found.append(f"strict reference option: {'on' if re.search(r'--require-first-reference', text) else 'off'}")
        if f"/{EXAMPLE_LIMITS}" in text:
            found.append("limits of the simulated supervisor: the invented example, not those of this unit")
    return found
