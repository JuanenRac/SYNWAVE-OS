#!/usr/bin/env python3
# =============================================================================
# SYNWAVE - tools/diagnose_cm5.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""One report of the state of a machine, to copy and send when something does not work.

    sudo python3 tools/diagnose_cm5.py                  # print the report
    sudo python3 tools/diagnose_cm5.py > report.txt     # keep it in a file

It only reads: services, ports, versions, health answers, disk, memory, temperature and the last warnings of the journal.
No password, token, key or certificate is printed: the files that hold them are never shown, and whatever looks like one
in a line of the journal is replaced by ***. Without sudo the journal and some ports may be missing.
"""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import air_cm5  # noqa: E402
import install_cm5  # noqa: E402
import system_cm5  # noqa: E402
import system_update  # noqa: E402
import update_cm5  # noqa: E402

UNITS = ("synwave-server", "synwave-web", "synwave-analyzer", "synwave-stations", "synwave-fm", "synwave-broadcastd", "synwave-supervisor", "synwave-update.path", "synwave-control.path",
         "synwave-system-update.path", "synwave-os-apply",
         "nexuswave-server", "nexuswave-web", "nexuswave-chain")
PORTS = {8470: "synwave server", 8471: "Studio HTTPS", 8472: "RF analyzer", 8480: "DAB+ stations", 9100: "EDI",
         9101: "ETI", 18543: "NEXUSWAVE HTTPS"}
VERSION_FILES = {"encoder": update_cm5.ENCODER_HOME + "/VERSION", "synwave-tools": update_cm5.TOOLS_HOME + "/VERSION",
                 "stations service (SYNWAVE-MUX)": update_cm5.STATIONS_HOME + "/VERSION"}
FIRST_TOKEN = "/etc/synwave/first-admin-token"

SECRETS = (
    (re.compile(r"-----BEGIN[^-]*-----.*", re.DOTALL), "***"),
    (re.compile(r"(\w+://)[^/\s@]+@"), r"\1***@"),
    (re.compile(r"(\w+://[^\s?\"']+)\?[^\s\"']+"), r"\1?***"),
    (re.compile(r"(?i)\b(bearer|basic)\s+[^\s\"']+"), r"\1 ***"),
    (re.compile(r"(?i)((?:token|password|passwd|secret|key|pin|authorization|cookie)[\w-]*[\"']?\s*[=:]\s*[\"']?)"
                r"(?!\*\*\*|bearer\b|basic\b)[^\s\"',;&]+"), r"\1***"),
    # Long random strings: tokens, hashes, keys. Paths are not one word of this kind.
    (re.compile(r"(?<![A-Za-z0-9_+=/.-])(?=[A-Za-z0-9_+=-]*[0-9])(?=[A-Za-z0-9_+=-]*[A-Za-z])[A-Za-z0-9_+=-]{28,}"), "***"),
)


def redact(text: str) -> str:
    for pattern, replacement in SECRETS:
        text = pattern.sub(replacement, text)
    return text


def output(command: list[str], timeout: int = 20) -> str:
    """What a command says; empty when it is not there."""
    if shutil.which(command[0]) is None:
        return ""
    try:
        done = subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=timeout, check=False,
                              stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout.strip()


def machine() -> list[str]:
    release = re.search(r'^PRETTY_NAME="?([^"\n]*)', update_cm5.read("/etc/os-release"), flags=re.MULTILINE)
    lines = [f"model: {update_cm5.read('/proc/device-tree/model').strip(chr(0)) or 'unknown'}",
             f"system: {release.group(1) if release else 'unknown'}, {platform.release()}, {platform.machine()}",
             f"time: {time.strftime('%Y-%m-%d %H:%M:%S %z')}",
             f"uptime: {output(['uptime', '-p']) or 'unknown'}"]
    lines += output(["df", "-h", "/"]).splitlines()
    lines += output(["free", "-m"]).splitlines()
    temperature = update_cm5.read("/sys/class/thermal/thermal_zone0/temp").strip()
    if temperature.isdecimal():
        lines.append(f"temperature: {int(temperature) / 1000:.1f} C")
    throttled = output(["vcgencmd", "get_throttled"])
    if throttled:
        lines.append(throttled)
    lines += output(["ip", "-brief", "-4", "address"]).splitlines()
    return lines


def versions() -> list[str]:
    lines = []
    try:
        for name, entry in sorted(json.loads(update_cm5.read(update_cm5.INSTALLED)).items()):
            previous = (entry.get("previous") or {}).get("version")
            lines.append(f"{name}: {entry['version']}" + (f" (before: {previous})" if previous else ""))
    except (ValueError, KeyError, TypeError, AttributeError):
        lines.append(f"SYNWAVE is not installed here, or {update_cm5.INSTALLED} cannot be read")
    for name, path in VERSION_FILES.items():
        value = update_cm5.read(path).strip()
        if value:
            lines.append(f"{name}: {value}")
    for node in ("/opt/synwave/node/bin/node", "node"):
        value = output([node, "--version"])
        if value:
            lines.append(f"{node}: {value}")
    if Path(FIRST_TOKEN).exists():
        lines.append(f"note: {FIRST_TOKEN} is still there (delete it after making your user)")
    return lines


def services() -> list[str]:
    lines = []
    for unit in UNITS:
        name = unit if "." in unit else unit + ".service"
        found = dict(line.split("=", 1) for line in output(
            ["systemctl", "show", "-p", "LoadState,ActiveState,SubState,UnitFileState,NRestarts", name]).splitlines()
            if "=" in line)
        if found.get("LoadState", "not-found") == "not-found":
            lines.append(f"{unit:<22} not installed")
        else:
            lines.append(f"{unit:<22} {found.get('ActiveState')}/{found.get('SubState')}, "
                         f"at boot: {found.get('UnitFileState') or '-'}, restarts: {found.get('NRestarts') or '-'}")
    failed = output(["systemctl", "--failed", "--no-legend", "--plain"])
    lines.append("failed units of the machine: " + (", ".join(line.split()[0] for line in failed.splitlines()) or "none"))
    return lines


def ports() -> list[str]:
    listening = output(["ss", "-H", "-ltnp"])
    if not listening:
        return ["the list of ports cannot be read (ss)"]
    lines = []
    for port, what in PORTS.items():
        holders = []
        for line in listening.splitlines():
            fields = line.split()
            if len(fields) >= 4 and fields[3].rsplit(":", 1)[-1] == str(port):
                program = re.search(r'\(\("([^"]+)"', line)
                holders.append(fields[3] + (f" ({program.group(1)})" if program else ""))
        lines.append(f"{port:>5} {what:<16} {', '.join(holders) or 'nothing listens'}")
    return lines


def checks() -> list[str]:
    return [f"{'ok  ' if good else 'FAIL'} {text}" for good, text in update_cm5.checks()]


def stations() -> list[str]:
    """Counts and states only: the addresses of the streams are not printed."""
    token = update_cm5.read(update_cm5.STATIONS_TOKEN).strip()
    if not token:
        return ["not asked (no stations service, or run with sudo)"]
    status, body = update_cm5.answer(f"{update_cm5.STATIONS_URL}/status", token=token)
    try:
        report = json.loads(body)
        lines = [f"multiplexer: {report['chain']['state']}, output {report['output']}, "
                 f"capacity {report['capacity']['used']} of {report['capacity']['total']}, radio output {report['on_air_rf']}"]
        for item in report["stations"]:
            alarms = ",".join(str(alarm.get("code")) for alarm in item.get("alarms", []))
            lines.append(f"station {item['id']}: {item.get('on_air')}, input {item.get('mux_input')}"
                         + (f", alarms {alarms}" if alarms else ""))
    except (ValueError, KeyError, TypeError, AttributeError):
        return [f"the stations service did not answer as expected (HTTP {status or 'no answer'})"]
    return lines


def settings(root: str = "/") -> list[str]:
    """What has been switched on or off on this machine: the optional system settings, the switches of the installer and
    the last update of the Debian packages. Names and states only."""
    installer = system_cm5.machine(root)
    lines = system_cm5.status(installer)
    for name, mark in (("RF analyzer", install_cm5.ANALYZER_OFF), ("update agent", install_cm5.UPDATES_OFF)):
        lines.append(f"{name}: " + ("switched off here (manage_cm5.py)" if installer.at(mark).exists() else "not switched off here"))
    lines += air_cm5.state(installer.at)
    port = system_cm5.discovery_port(installer)
    lines.append("discovery of apps: " + (f"on, port {port}/udp" if port else "off"))
    try:
        report = json.loads(installer.at(system_update.REPORT).read_text(encoding="utf-8"))
        lines.append(f"Debian packages from Studio, last order: {report['state']}"
                     + (f" ({report['error']})" if report.get("error") else "")
                     + (", a restart of the machine is asked for" if report.get("reboot_required") else ""))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        lines.append("Debian packages from Studio: no order so far, or its report cannot be read")
    return lines


def journal() -> list[str]:
    lines = []
    for unit in UNITS:
        if "." in unit:
            continue
        state = output(["systemctl", "is-active", unit])
        # A unit that does not run: its last lines of any kind. One that runs: its warnings only.
        level = [] if state in ("failed", "activating") else ["-p", "warning"]
        said = output(["journalctl", "-b", "-u", unit, "-n", "12", "--no-pager", "-o", "short", "-q", *level])
        if said:
            lines.append(f"--- {unit}")
            lines += [line[:300] for line in said.splitlines()]
    return lines or ["no warnings of these services since the machine started (the journal needs sudo)"]


SECTIONS = (("machine", machine), ("versions", versions), ("settings", settings), ("services", services), ("ports", ports), ("checks", checks),
            ("DAB+ stations", stations), ("last warnings", journal))


def report() -> str:
    parts = ["SYNWAVE diagnosis (no password, token or key is printed)"]
    if hasattr(os, "geteuid") and os.geteuid() != 0:
        parts.append("note: run without sudo, so parts are missing")
    for title, section in SECTIONS:
        try:
            lines = section()
        except Exception as error:  # one broken part must not take the rest of the report with it
            lines = [f"this part could not be read: {error.__class__.__name__}: {error}"]
        parts.append(f"\n== {title}")
        parts += [redact(line) for line in lines]
    parts.append("\n== end")
    return "\n".join(parts)


def main() -> int:
    if len(sys.argv) > 1:
        print(__doc__)
        return 0 if sys.argv[1] in ("-h", "--help") else 2
    print(report())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
