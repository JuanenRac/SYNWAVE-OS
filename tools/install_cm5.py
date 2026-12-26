#!/usr/bin/env python3
# =============================================================================
# SYNWAVE - tools/install_cm5.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""Installs SYNWAVE-SERVER and SYNWAVE-STUDIO on a Linux arm64 machine that may already run other software, and the RF
analyzer (SYNWAVE-RF-ANALYZER) when its signed wheel is beside the two packages. The analyzer runs IN SIMULATION
(synthetic signal, everything it answers marked as simulated) and is receive only. A new installation leaves it switched
off: --start-analyzer, Studio or manage_cm5.py analyzer on switches it on. An upgrade keeps it as it is, on or off.

The update agent is ready to install signed releases, and the server takes none until an administrator switches a way of
updating on in Studio; manage_cm5.py updates off keeps the agent from installing, also through upgrades.

Without --apply (or with --plan) it only prints what it would do. An upgrade is one step: the previous programs, unit
files, settings, certificate and Node.js come back when the new ones do not answer, or on the next run when this one was
cut; the state of the server is copied before its new version starts. The certificate is made once and then kept, so that
a screen paired with its fingerprint keeps working (manage_cm5.py fingerprint shows it). On a first install it makes the token of the first
administrator on the machine, in /etc/synwave/first-admin-token (root only); it is never printed. It writes under /opt/synwave, /etc/synwave,
/var/lib/synwave-update and its own unit files, creates no user (the services use DynamicUser; system_cm5.py
changes that when asked), never touches the firewall and starts nothing unless --start or --https is given. Packages have to be signed (see SYNWAVE-INFRA).
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import io
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

SOURCE = Path(__file__).resolve().parent.parent
SERVER_PORT = 8470
HTTPS_PORT = 8471
# On this computer only. Not the 8095 of the analyzer's own settings: it lies in the ports left to other software.
ANALYZER_PORT = 8472
# Ports other software of the same machine listens on (HYDRA-UMC, A.R.M.O.R., NEXUSWAVE and the usual web and broker ports).
TAKEN_PORTS = frozenset({80, 443, 1883, 3000, 4840, 5000, 8000, 8081, 8443, 8883, 50090, 50114, SERVER_PORT, ANALYZER_PORT}
                        | set(range(8090, 8117)) | set(range(18080, 18091)) | {18190, 18443, 18444, 18543, 18883})
NAME = re.compile(r"synwave-(server|studio)-((?:[0-9]{1,6}\.){2,3}[0-9]{1,6})\.tgz")
REQUIRED = {"server": "dist/server.mjs", "studio": "dist/index.html"}
# The analyzer is optional: a pure Python wheel, unpacked as it is (no pip), run with the Python and NumPy of the system.
WHEEL = re.compile(r"synwave_analyzer-((?:[0-9]{1,6}\.){2,3}[0-9]{1,6})-py3-none-any\.whl")
ANALYZER_FILES = ("synwave_analyzer/__main__.py", "synwave_analyzer/receiver.json")
COMPONENTS = ("server", "studio", "analyzer")
# The folder under /opt/synwave of the parts whose folder is not named like them (the update agent installs them too).
LINKS = {"mux": "dab", "tools": "dab-tools", "agent": "update-agent"}
# What a release of this repository holds for os_apply.py, which the update agent runs through synwave-os-apply.service.
OS_FOLDERS = ("config", "systemd", "tools")
PYTHON = "/usr/bin/python3"
ANALYZER_UNIT = "etc/systemd/system/synwave-analyzer.service"
ANALYZER_SETTINGS = "etc/synwave/analyzer.json"
ANALYZER_OFF = "etc/synwave/analyzer.off"
ANALYZER_URL = f"http://127.0.0.1:{ANALYZER_PORT}"
AGENT_SETTINGS = "etc/synwave/update-agent.env"
# There while the owner of the machine chose that the update agent installs nothing.
UPDATES_OFF = "etc/synwave/updates.off"
# Watched for a request of the server: they are started with it.
PATH_UNITS = ("synwave-update.path", "synwave-control.path", "synwave-system-update.path")
# (file in this repository, place on the machine, mode)
UNITS = (
    ("systemd/synwave-server.service", "etc/systemd/system/synwave-server.service", 0o644),
    ("systemd/synwave-server.service.d/update.conf", "etc/systemd/system/synwave-server.service.d/update.conf", 0o644),
    ("systemd/synwave-server.service.d/security.conf", "etc/systemd/system/synwave-server.service.d/security.conf", 0o644),
    ("systemd/synwave-update.service", "etc/systemd/system/synwave-update.service", 0o644),
    ("systemd/synwave-update.path", "etc/systemd/system/synwave-update.path", 0o644),
    ("systemd/synwave-web.service", "etc/systemd/system/synwave-web.service", 0o644),
    ("systemd/synwave-analyzer.service", ANALYZER_UNIT, 0o644),
    ("tools/synwave_web.mjs", "opt/synwave/web/synwave_web.mjs", 0o644),
    ("tools/synwave_ready.mjs", "opt/synwave/web/synwave_ready.mjs", 0o644),
    ("systemd/synwave-control.service", "etc/systemd/system/synwave-control.service", 0o644),
    ("systemd/synwave-control.path", "etc/systemd/system/synwave-control.path", 0o644),
    ("tools/synwave_control.py", "opt/synwave/control/synwave_control.py", 0o644),
    ("systemd/synwave-system-update.service", "etc/systemd/system/synwave-system-update.service", 0o644),
    ("systemd/synwave-system-update.path", "etc/systemd/system/synwave-system-update.path", 0o644),
    ("tools/system_update.py", "opt/synwave/control/system_update.py", 0o644),
    ("tools/manage_cm5.py", "opt/synwave/control/manage_cm5.py", 0o644),
    ("tools/install_cm5.py", "opt/synwave/control/install_cm5.py", 0o644),
    ("tools/system_cm5.py", "opt/synwave/control/system_cm5.py", 0o644),
    ("tools/air_cm5.py", "opt/synwave/control/air_cm5.py", 0o644),
    ("systemd/synwave-os-apply.service", "etc/systemd/system/synwave-os-apply.service", 0o644),
)
SETTINGS = ("synwave.env", "update.env", "update-agent.env", "web.env")
UNPACKED_MAX = 200 * 1024 * 1024
# The server runs as a user that does not exist on disk, so systemd hands it a copy of the file only root can read.
DATA_DIR = "/var/lib/synwave/data"
# The path the units of this repository name; --node puts another one in the installed copies.
NODE = "/usr/bin/node"
# The Node.js of SYNWAVE alone, unpacked from an official archive (--node-archive).
OWN_NODE = "/opt/synwave/node/bin/node"
NODE_FOLDER = re.compile(r"(node-v([0-9]{1,3})\.([0-9]{1,4})\.[0-9]{1,4})-linux-(?:arm64|x64)")
# The oldest Node.js SYNWAVE-SERVER runs on (its database is the SQLite that Node.js carries).
NODE_OLDEST = (22, 13)
NODE_UNPACKED_MAX = 600 * 1024 * 1024
JOURNAL = "var/lib/synwave-update/install-journal.json"
INSTALLED = "var/lib/synwave-update/installed.json"
AGENT = "opt/synwave/update-agent/update-agent.mjs"
SECURITY_CREDENTIAL = "/run/credentials/synwave-server.service/security.json"
CERTIFICATE = "etc/synwave/tls/server.crt"
KEY = "etc/synwave/tls/server.key"
# The state of the server. The history of the readings is left out of the copy: it grows large and no program needs it.
STATE = "var/lib/synwave/data"
LEFT_OUT = "history"
STATE_COPY = "var/lib/synwave-update/data-before-upgrade"


class Refused(Exception):
    """A reason not to install; nothing has been changed when it is raised before apply()."""


def version_key(version: str) -> tuple[int, ...]:
    parts = [int(part) for part in version.split(".")]
    return tuple(parts + [0] * (4 - len(parts)))


def run(command: list[str]) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(command, capture_output=True, check=False)


def certificate_der(pem: bytes) -> bytes:
    """The first certificate of a PEM file: the one of this server, also when a chain follows it."""
    found = re.search(rb"-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----", pem, flags=re.DOTALL)
    try:
        if found is None:
            raise ValueError("no certificate")
        return ssl.PEM_cert_to_DER_cert(found.group(0).decode("ascii"))
    except ValueError as error:
        raise Refused("the certificate file holds no readable certificate") from error


def fingerprint_lines(der: bytes) -> list[str]:
    """SHA-256 of the certificate, written as the screen writes it: two lines of 16 bytes."""
    pairs = [f"{byte:02X}" for byte in hashlib.sha256(der).digest()]
    return [":".join(pairs[:16]), ":".join(pairs[16:])]


def state_files(folder: Path) -> dict[str, Path]:
    """The files of the state of the server but the history. A link inside is refused: a copy would not hold its content."""
    # The folder itself is reached through the link systemd makes (var/lib/synwave -> private/synwave).
    if folder.is_symlink():
        raise Refused(f"{folder} is a link: the state of the server is not behind one of its own")
    base = folder.resolve()
    found: dict[str, Path] = {}

    def failed(error: OSError) -> None:
        raise Refused(f"the state of the server cannot be read: {error}")

    for where, folders, files in os.walk(base, onerror=failed):
        if Path(where) == base and LEFT_OUT in folders:
            folders.remove(LEFT_OUT)
        for name in folders + files:
            if Path(where, name).is_symlink():
                raise Refused(f"{Path(where, name)} is a link: a copy of the state would not hold what it points at")
        for name in files:
            found[Path(where, name).relative_to(base).as_posix()] = Path(where, name)
    return found


def source_version() -> str | None:
    """The version of the SYNWAVE-OS these files are."""
    try:
        return str(json.loads((SOURCE / "synwave.project.json").read_text(encoding="utf-8"))["version"])
    except (OSError, ValueError, KeyError):
        try:
            return (SOURCE / "VERSION").read_text(encoding="utf-8").strip() or None
        except OSError:
            return None


def signature_ok(public_key: str, message: bytes, signature: bytes) -> bool:
    """Ed25519 check by openssl, from the 32 bytes of the public key written in hexadecimal."""
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        (work / "key.der").write_bytes(bytes.fromhex("302a300506032b6570032100" + public_key))
        (work / "message").write_bytes(message)
        (work / "signature").write_bytes(signature)
        done = run(["openssl", "pkeyutl", "-verify", "-pubin", "-keyform", "DER", "-inkey", str(work / "key.der"), "-rawin",
                    "-in", str(work / "message"), "-sigfile", str(work / "signature")])
    return done.returncode == 0


def members(archive: bytes) -> list[tuple[str, bytes]]:
    """The files of a package; anything that is not a plain file or folder, or that would leave its folder, is refused."""
    found: list[tuple[str, bytes]] = []
    total = 0
    try:
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
            for info in tar:
                if info.isdir():
                    continue
                path = PurePosixPath(info.name)
                if not info.isfile() or path.is_absolute() or ".." in path.parts or not re.fullmatch(r"[A-Za-z0-9._@+/-]{1,255}", info.name):
                    raise Refused(f"unsafe entry in the package: {info.name!r}")
                total += info.size
                if total > UNPACKED_MAX or len(found) >= 5000:
                    raise Refused("the package is too large")
                found.append((info.name, tar.extractfile(info).read()))  # type: ignore[union-attr]
    except (tarfile.TarError, OSError, EOFError) as error:
        raise Refused(f"the package is not a readable .tgz ({error.__class__.__name__})") from error
    return found


def wheel_members(archive: bytes) -> list[tuple[str, bytes]]:
    """The files of a wheel, under the same rules as those of a package."""
    found: list[tuple[str, bytes]] = []
    total = 0
    try:
        with zipfile.ZipFile(io.BytesIO(archive)) as wheel:
            for info in wheel.infolist():
                if info.is_dir():
                    continue
                path = PurePosixPath(info.filename)
                if path.is_absolute() or ".." in path.parts or not re.fullmatch(r"[A-Za-z0-9._@+/-]{1,255}", info.filename):
                    raise Refused(f"unsafe entry in the package: {info.filename!r}")
                total += info.file_size
                if total > UNPACKED_MAX or len(found) >= 5000:
                    raise Refused("the package is too large")
                found.append((info.filename, wheel.read(info)))
    except (zipfile.BadZipFile, OSError, EOFError) as error:
        raise Refused(f"the package is not a readable wheel ({error.__class__.__name__})") from error
    return found


def wheels(folder: Path) -> list[tuple[str, Path]]:
    return [(match.group(1), path) for path in folder.iterdir() if (match := WHEEL.fullmatch(path.name))]


def read_package(folder: Path, component: str, public_key: str) -> dict:
    """The newest signed package of one component, fully checked."""
    if component == "analyzer":
        found = wheels(folder)
    else:
        found = [(match.group(2), path) for path in folder.iterdir() if (match := NAME.fullmatch(path.name)) and match.group(1) == component]
    if not found:
        raise Refused(f"no synwave-{component}-X.Y.Z.tgz in {folder}")
    version, path = max(found, key=lambda item: version_key(item[0]))
    for suffix in (".sha256", ".sig"):
        if not path.with_name(path.name + suffix).is_file():
            raise Refused(f"{path.name}{suffix} is missing: sign the package first")
    archive = path.read_bytes()
    digest = hashlib.sha256(archive).hexdigest()
    if path.with_name(path.name + ".sha256").read_text(encoding="ascii", errors="replace").split()[:1] != [digest]:
        raise Refused(f"{path.name} does not match its .sha256")
    signature = path.with_name(path.name + ".sig").read_text(encoding="ascii", errors="replace").strip()
    if not re.fullmatch(r"[0-9a-f]{128}", signature) or not signature_ok(
            public_key, f"synwave-pkg/1|{component}|{version}|{digest}".encode(), bytes.fromhex(signature)):
        raise Refused(f"the signature of {path.name} is not right")
    files = wheel_members(archive) if component == "analyzer" else members(archive)
    names = {name for name, _ in files}
    for wanted in ANALYZER_FILES if component == "analyzer" else (REQUIRED[component],):
        if wanted not in names:
            raise Refused(f"{path.name} lacks {wanted}")
    if component == "server":
        try:
            stated = json.loads(dict(files)["package.json"])["version"]
        except (KeyError, ValueError, TypeError) as error:
            raise Refused(f"{path.name} has no readable package.json") from error
        if stated != version or "package-lock.json" not in names:
            raise Refused(f"{path.name}: package.json or package-lock.json does not fit the name")
    return {"component": component, "version": version, "name": path.name, "files": files}


def node_archive(path: Path, digest: str) -> str:
    """The folder name inside an official Node.js archive for Linux whose SHA-256 is the given one."""
    if not re.fullmatch(r"[0-9a-f]{64}", digest or ""):
        raise Refused("--node-sha256 must be the 64 hexadecimal digits of SHASUMS256.txt for that archive")
    if not path.is_file():
        raise Refused(f"{path} does not exist")
    found = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            found.update(block)
    if found.hexdigest() != digest:
        raise Refused(f"{path.name} does not match --node-sha256")
    match = NODE_FOLDER.fullmatch(re.sub(r"\.tar\.(?:xz|gz)$", "", path.name))
    if match is None or (int(match.group(2)), int(match.group(3))) < NODE_OLDEST:
        raise Refused("--node-archive must be an official node-vX.Y.Z-linux-arm64.tar.xz of Node.js 22.13 or newer")
    return match.group(1)


class Installer:
    def __init__(self, options: argparse.Namespace):
        self.options = options
        # Which of the two were typed: only those are written over an existing web.env.
        self.given = {key: value for key, value in (("SYNWAVE_WEB_HOST", options.https_bind), ("SYNWAVE_WEB_PORT", options.https_port))
                      if value is not None}
        self.root = Path(options.root).resolve()
        # Where npm and node are run from; differs from node() only while a new own Node.js is not switched in yet.
        self.tool_node: str | None = None
        self.new_node: str | None = None
        # Whether this run leaves the analyzer running, and why it cannot be installed here.
        self.analyzer = False
        # A new analyzer nobody asked to start: installed, and marked as switched off.
        self.analyzer_new_off = False
        self.analyzer_note: str | None = None
        # A root other than / is a staging tree: files are written, no command of the system is run.
        self.live = self.root == Path(self.root.anchor) and os.name == "posix"

    def at(self, relative: str) -> Path:
        return self.root / relative

    def web_setting(self, key: str) -> str | None:
        """A value of the web.env already on the machine."""
        try:
            text = self.at("etc/synwave/web.env").read_text(encoding="utf-8")
        except OSError:
            return None
        found = re.search(rf"^{key}=(.*)$", text, flags=re.MULTILINE)
        return found.group(1).strip() if found and found.group(1).strip() else None

    def effective_web(self) -> None:
        """An address or port that was not typed is the installed one, else the default."""
        o = self.options
        if o.https_bind is None:
            o.https_bind = self.web_setting("SYNWAVE_WEB_HOST") or "127.0.0.1"
        if o.https_port is None:
            installed = self.web_setting("SYNWAVE_WEB_PORT")
            o.https_port = int(installed) if installed and installed.isdecimal() else HTTPS_PORT

    def node(self) -> str:
        """Own one with --node-archive, else --node, else the one the installed server already uses, else the system's."""
        if self.options.node_archive:
            return OWN_NODE
        if self.options.node:
            return self.options.node
        try:
            unit = self.at("etc/systemd/system/synwave-server.service").read_text(encoding="utf-8")
        except OSError:
            return NODE
        found = re.search(r"^ExecStart=(\S+)", unit, flags=re.MULTILINE)
        return found.group(1) if found else NODE

    def npm(self) -> str:
        return str(PurePosixPath(self.tool_node or self.node()).parent / "npm")

    def unit_text(self, source: str) -> bytes:
        data = (SOURCE / source).read_bytes()
        node = self.node()
        if node == NODE or not source.endswith(".service"):
            return data
        text = data.decode("utf-8")
        if source == "systemd/synwave-update.service":
            # The update agent calls npm by name, and npm looks for node the same way.
            folder = PurePosixPath(node).parent
            text = text.replace(f"ExecStart={NODE} ", f"Environment=PATH={folder}:/usr/sbin:/usr/bin:/sbin:/bin\nExecStart={NODE} ")
        return text.replace(f"ExecStart={NODE} ", f"ExecStart={node} ").encode()

    def installed(self) -> dict:
        try:
            return json.loads(self.at(INSTALLED).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    # ---------------------------------------------------------------- checks
    def check(self) -> list[dict]:
        o = self.options
        self.effective_web()
        if not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", o.public_host):
            raise Refused("--public-host must be a host name or an IPv4 address")
        if not re.fullmatch(r"[0-9a-f]{64}", o.public_key):
            raise Refused("--public-key must be the 64 hexadecimal digits of the public Ed25519 key")
        node = self.node()
        parts = PurePosixPath(node).parts
        if not re.fullmatch(r"/[A-Za-z0-9._/+-]+", node) or ".." in parts or parts[1] in ("home", "root", "tmp", "run"):
            # The services cannot see the home folders, and a folder anyone may write to is no place for a program.
            raise Refused("--node must be the absolute path of a node program outside /home, /root, /tmp and /run")
        try:
            ipaddress.IPv4Address(o.https_bind)
        except ValueError as error:
            raise Refused("--https-bind must be an IPv4 address") from error
        if not 1024 <= o.https_port <= 65535 or o.https_port in TAKEN_PORTS:
            raise Refused(f"--https-port {o.https_port} is privileged or belongs to other software of the machine")
        if bool(o.tls_cert) != bool(o.tls_key):
            raise Refused("--tls-cert and --tls-key go together")
        for path in (o.tls_cert, o.tls_key):
            if path and not Path(path).is_file():
                raise Refused(f"{path} does not exist")
        if o.tls_cert:
            try:
                ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(o.tls_cert, o.tls_key, password="")
            except (ssl.SSLError, OSError) as error:
                raise Refused("--tls-cert and --tls-key are not a certificate and its key without a password") from error
        elif os.path.lexists(self.at(CERTIFICATE)) != os.path.lexists(self.at(KEY)):
            # Making a new pair here would change the fingerprint the screens trust.
            raise Refused(f"only one of /{CERTIFICATE} and /{KEY} is there: put the other one back (a backup), "
                          "or remove both to make a new certificate and pair every screen again")
        prefix = self.at("opt/synwave")
        # "dab" is the folder the stations installer of SYNWAVE-MUX makes; it may have run before this one.
        if prefix.is_dir() and any(item.name != "dab" for item in prefix.iterdir()) and not (prefix / ".synwave-install").is_file() and not (prefix / "releases").is_dir():
            raise Refused(f"{prefix} holds something this installer did not put there")
        for _, place, _ in UNITS:
            path = self.at(place)
            if path.is_file() and "SYNWAVE" not in path.read_text(encoding="utf-8", errors="replace").upper():
                raise Refused(f"{path} belongs to something else")
        if o.node_archive:
            self.new_node = node_archive(Path(o.node_archive), o.node_sha256)
        elif o.node_sha256:
            raise Refused("--node-sha256 goes with --node-archive")
        if not Path(o.packages).is_dir():
            raise Refused(f"{o.packages} is not a folder")
        packages = [read_package(Path(o.packages), component, o.public_key) for component in ("server", "studio")]
        known = self.installed()
        if wheels(Path(o.packages)):
            wheel = read_package(Path(o.packages), "analyzer", o.public_key)
            self.analyzer_note = self.analyzer_missing("analyzer" in known)
            if self.analyzer_note is None:
                packages.append(wheel)
        brought = any(p["component"] == "analyzer" for p in packages)
        self.analyzer_new_off = brought and "analyzer" not in known and not o.start_analyzer
        self.analyzer = (("analyzer" in known or brought) and not self.analyzer_new_off
                         and (o.start_analyzer or not self.at(ANALYZER_OFF).exists()))
        for package in packages:
            entry = known.get(package["component"])
            package["keep"] = bool(entry) and entry["version"] == package["version"]
            if entry and version_key(package["version"]) < version_key(entry["version"]) and not o.downgrade:
                raise Refused(f"{package['component']} {entry['version']} is installed; {package['version']} is older (--downgrade)")
        if self.live:
            self.check_machine()
        return packages

    def analyzer_missing(self, installed: bool) -> str | None:
        """Why the analyzer cannot be installed here. It never stops the installation of the rest."""
        if not self.live or installed:
            return None
        if not Path(PYTHON).is_file() or run([PYTHON, "-c", "import numpy"]).returncode != 0:
            return "NumPy for the Python of the system is needed: sudo apt install python3-numpy"
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind(("127.0.0.1", ANALYZER_PORT))
            except OSError:
                return f"127.0.0.1:{ANALYZER_PORT} is not free"
        return None

    def node_runs(self, program: str) -> None:
        try:
            node = run([program, "--version"]) if Path(program).is_file() else None
        except OSError:
            node = None
        match = re.match(rb"v(\d+)\.(\d+)\.", node.stdout) if node and node.returncode == 0 else None
        if match is None or (int(match.group(1)), int(match.group(2))) < NODE_OLDEST:
            raise Refused(f"Node.js 22.13 or newer is needed at {program} (--node or --node-archive gives another one)")

    def check_machine(self) -> None:
        tools = ["openssl", "systemctl"]
        # An own Node.js of this run is looked at once it is unpacked.
        if not self.new_node:
            self.node_runs(self.node())
            tools.insert(0, self.npm())
        for tool in tools:
            if shutil.which(tool) is None:
                raise Refused(f"{tool} is needed")
        # A port held by our own running service is not looked at; a changed address or port is, even while it runs.
        o = self.options
        web_same = (self.web_setting("SYNWAVE_WEB_HOST"), self.web_setting("SYNWAVE_WEB_PORT")) == (o.https_bind, str(o.https_port))
        for unit, address, port, ours in (("synwave-server", "127.0.0.1", SERVER_PORT, True),
                                          ("synwave-web", o.https_bind, o.https_port, web_same)):
            if ours and run(["systemctl", "is-active", "--quiet", f"{unit}.service"]).returncode == 0:
                continue
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                try:
                    probe.bind((address, port))
                except OSError as error:
                    raise Refused(f"{address}:{port} is not free ({error.strerror})") from error

    # ---------------------------------------------------------------- plan
    def settings_text(self, name: str) -> str:
        o = self.options
        text = (SOURCE / "config" / name).read_text(encoding="utf-8")

        def put(key: str, value: str) -> None:
            nonlocal text
            text, changed = re.subn(rf"^{key}=.*$", lambda _: f"{key}={value}", text, flags=re.MULTILINE)
            if not changed:
                text += f"{key}={value}\n"

        if name == "synwave.env":
            put("SYNWAVE_ALLOWED_ORIGINS", f"https://{o.public_host}:{o.https_port}")
            return self.server_keys(text)
        elif name == "web.env":
            put("SYNWAVE_WEB_HOST", o.https_bind)
            put("SYNWAVE_WEB_PORT", str(o.https_port))
        else:
            # The key alone installs nothing: every way of updating stays switched off.
            put("SYNWAVE_UPDATE_PUBLIC_KEY", o.public_key)
        return text

    def web_text(self, text: str) -> str:
        """The installed web.env with the address and the port typed in this run."""
        for key, value in self.given.items():
            text, changed = re.subn(rf"^{key}=.*$", lambda _: f"{key}={value}", text, flags=re.MULTILINE)
            if not changed:
                text = text + ("" if not text or text.endswith("\n") else "\n") + f"{key}={value}\n"
        return text

    def server_keys(self, text: str) -> str:
        """The settings the server needs on this machine; a value already given is kept, except the proxy switch with --https."""
        for key, value in (("SYNWAVE_DATA_DIR", DATA_DIR), ("SYNWAVE_SECURITY_FILE", SECURITY_CREDENTIAL),
                           ("SYNWAVE_TRUST_PROXY", "1" if self.options.https else "0")):
            found = re.search(rf"^{key}=(.*)$", text, flags=re.MULTILINE)
            if found is None:
                text = text + ("" if not text or text.endswith("\n") else "\n") + f"{key}={value}\n"
            elif not found.group(1) or (key == "SYNWAVE_TRUST_PROXY" and self.options.https):
                text = text[:found.start()] + f"{key}={value}" + text[found.end():]
        # The analyzer of this machine; an address already given (another analyzer) is kept.
        if self.analyzer:
            found = re.search(r"^SYNWAVE_ANALYZER_URL=(.*)$", text, flags=re.MULTILINE)
            if found is None:
                text = text + ("" if not text or text.endswith("\n") else "\n") + f"SYNWAVE_ANALYZER_URL={ANALYZER_URL}\n"
            elif not found.group(1).strip():
                text = text[:found.start()] + f"SYNWAVE_ANALYZER_URL={ANALYZER_URL}" + text[found.end():]
        # Studio opens its live channel from this origin, so with --https the server has to know it.
        allowed = re.search(r"^SYNWAVE_ALLOWED_ORIGINS=(.*)$", text, flags=re.MULTILINE)
        if self.options.https and allowed:
            origin = f"https://{self.options.public_host}:{self.options.https_port}"
            origins = [item.strip() for item in allowed.group(1).split(",") if item.strip()]
            if origin not in origins:
                text = text[:allowed.start(1)] + ",".join([*origins, origin]) + text[allowed.end(1):]
        # The certificate of the HTTPS front and its port: the server puts the fingerprint in the QR that pairs an app and
        # in its discovery answer. Values already given are kept, except a port typed in this run.
        for key, value, typed in (("SYNWAVE_CERT_FILE", f"/{CERTIFICATE}", False),
                                  ("SYNWAVE_PUBLIC_PORT", str(self.options.https_port), "SYNWAVE_WEB_PORT" in self.given)):
            found = re.search(rf"^{key}=(.*)$", text, flags=re.MULTILINE)
            if found is None:
                text = text + ("" if not text or text.endswith("\n") else "\n") + f"{key}={value}\n"
            elif not found.group(1).strip() or typed:
                text = text[:found.start()] + f"{key}={value}" + text[found.end():]
        return text

    def plan(self, packages: list[dict]) -> list[str]:
        o = self.options
        lines = []
        for package in packages:
            state = "already installed, kept" if package["keep"] else "signature and checksum verified"
            lines.append(f"{package['component']} {package['version']} from {package['name']} ({state})")
        lines.append(f"Node.js: {self.node()} (the system's own is not changed)")
        if self.analyzer_note:
            lines.append(f"the RF analyzer is left out: {self.analyzer_note}")
        elif self.analyzer_new_off:
            lines.append("the RF analyzer (simulation) is installed switched off (--start-analyzer, or manage_cm5.py analyzer on)")
        elif self.analyzer:
            lines.append(f"RF analyzer IN SIMULATION on 127.0.0.1:{ANALYZER_PORT} (synthetic signal, receive only), and the server "
                         "pointed at it; manage_cm5.py analyzer off switches it off")
        elif self.at(ANALYZER_OFF).exists():
            lines.append("the RF analyzer stays switched off (manage_cm5.py analyzer on)")
        if self.new_node:
            lines.append(f"unpack {self.new_node} into /opt/synwave/{self.new_node}, for SYNWAVE alone")
        lines.append("programs under /opt/synwave (releases/, with the links server and studio)")
        with_analyzer = "analyzer" in self.installed() or any(p["component"] == "analyzer" for p in packages)
        lines += [f"write /{place}" for _, place, _ in UNITS if with_analyzer or place != ANALYZER_UNIT]
        for name in SETTINGS:
            path = self.at(f"etc/synwave/{name}")
            if not path.exists():
                lines.append(f"write /etc/synwave/{name}")
            elif name == "web.env" and self.web_text(path.read_text(encoding="utf-8")) != path.read_text(encoding="utf-8"):
                lines.append("write the given HTTPS address and port into /etc/synwave/web.env")
            else:
                lines.append(f"keep the existing /etc/synwave/{name}")
        current = self.at("etc/synwave/synwave.env")
        if current.is_file() and self.server_keys(current.read_text(encoding="utf-8")) != current.read_text(encoding="utf-8"):
            lines.append("add the data folder, users file, proxy settings, web origin and certificate the server needs to "
                         "/etc/synwave/synwave.env")
        if self.at("etc/synwave/security.json").exists():
            lines.append("keep the existing /etc/synwave/security.json")
        else:
            lines.append("make the first administrator: /etc/synwave/security.json, its token in /etc/synwave/first-admin-token (root only, never printed)")
        if o.tls_cert:
            lines.append("copy the given certificate and key to /etc/synwave/tls/")
        elif self.at(CERTIFICATE).exists():
            lines.append("keep the existing certificate in /etc/synwave/tls/ (same fingerprint for the screens)")
        else:
            lines.append(f"make a self-signed certificate for {o.public_host} in /etc/synwave/tls/")
        lines.append(f"server: 127.0.0.1:{SERVER_PORT}; Studio: https://{o.public_host}:{o.https_port} (listening on {o.https_bind})")
        lines.append("start synwave-server" if o.start or o.https else "start nothing")
        lines.append("enable synwave-web (HTTPS)" if o.https else "HTTPS stays off")
        if self.installed() and any(p["component"] == "server" and not p["keep"] for p in packages):
            lines.append(f"copy the state of the server, without its history, to /{STATE_COPY}")
        if self.at(UPDATES_OFF).exists():
            lines.append("the update agent stays switched off (manage_cm5.py updates on)")
        else:
            lines.append("the update agent is ready for signed releases; the server takes none until an administrator switches "
                         "updating on in Studio")
        lines.append("signing in is needed to read any data; firewall untouched")
        return lines

    # ---------------------------------------------------------------- apply
    def write(self, path: Path, data: bytes, mode: int) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        next_path = path.with_name(path.name + ".new")
        next_path.unlink(missing_ok=True)
        with open(os.open(next_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode), "wb") as handle:
            handle.write(data)
        os.chmod(next_path, mode)
        os.replace(next_path, path)

    def command(self, command: list[str], cwd: Path | None = None) -> None:
        if not self.live:
            print(f"[synwave] staging tree, not run: {' '.join(command)}")
            return
        path = f"{PurePosixPath(self.tool_node or self.node()).parent}{os.pathsep}{os.environ.get('PATH', os.defpath)}"
        done = subprocess.run(command, cwd=cwd, check=False, env={**os.environ, "PATH": path})
        if done.returncode != 0:
            raise Refused(f"{' '.join(command)} failed with code {done.returncode}")

    def switch(self, name: str, target: str) -> None:
        """Points the link /opt/synwave/<name> somewhere else in one step."""
        link = self.at(f"opt/synwave/{name}")
        next_link = link.with_name(f"{name}.next")
        next_link.unlink(missing_ok=True)
        os.symlink(Path(target), next_link, target_is_directory=True)
        os.replace(next_link, link)

    def point(self, component: str, folder: str) -> None:
        self.switch(LINKS.get(component, component), f"releases/{folder}")

    def node_link(self) -> str | None:
        link = self.at("opt/synwave/node")
        return os.readlink(link) if link.is_symlink() else None

    def unpack_node(self) -> None:
        """The archive, already checked, into a folder of its own; nothing of the system is touched."""
        target = self.at(f"opt/synwave/{self.new_node}")
        if not (target / "bin/node").is_file():
            next_target = target.with_name(target.name + ".new")
            shutil.rmtree(next_target, ignore_errors=True)
            next_target.mkdir(parents=True)
            with tarfile.open(self.options.node_archive) as tar:
                members, total = [], 0
                for info in tar:
                    top, _, rest = info.name.partition("/")
                    total += info.size
                    if NODE_FOLDER.fullmatch(top) is None or total > NODE_UNPACKED_MAX:
                        raise Refused(f"unexpected entry in the Node.js archive: {info.name!r}")
                    if rest:
                        members.append(info.replace(name=rest, deep=False))
                try:
                    # The "data" filter refuses links and names that leave the folder.
                    tar.extractall(next_target, members=members, filter="data")
                except tarfile.TarError as error:
                    raise Refused(f"unsafe entry in the Node.js archive ({error.__class__.__name__})") from error
            if not (next_target / "bin/node").is_file():
                raise Refused("the Node.js archive has no bin/node")
            shutil.rmtree(target, ignore_errors=True)
            next_target.rename(target)
        self.tool_node = str(target / "bin/node")
        if self.live:
            self.node_runs(self.tool_node)

    def restart(self, unit: str) -> None:
        # A unit that failed too often is refused a start until this; it fails harmlessly when there is nothing to reset.
        if self.live:
            run(["systemctl", "reset-failed", unit])
        self.command(["systemctl", "restart", unit])

    # ---------------------------------------------------------------- journal
    def remember_state(self, known: dict) -> None:
        """What an upgrade is about to change, on disk before the first change."""
        files: dict[str, object] = {}
        kept = [place for _, place, _ in UNITS] + [AGENT, CERTIFICATE, KEY, ANALYZER_SETTINGS, ANALYZER_OFF, UPDATES_OFF]
        kept += [f"etc/synwave/{name}" for name in SETTINGS]
        for place in kept:
            path = self.at(place)
            if path.is_symlink():
                files[place] = {"link": os.readlink(path)}
            else:
                files[place] = base64.b64encode(path.read_bytes()).decode("ascii") if path.is_file() else None
        running = [unit for unit in ("synwave-server.service", "synwave-web.service", "synwave-analyzer.service")
                   if self.live and run(["systemctl", "is-active", "--quiet", unit]).returncode == 0]
        state = {"installed": known, "files": files, "node": self.node_link(), "running": running}
        self.write(self.at(JOURNAL), json.dumps(state).encode(), 0o600)

    def copy_state(self) -> bool:
        """A copy of the state of the server, taken before its new version starts; False when there is none yet."""
        source = self.at(STATE)
        if not source.is_dir():
            if self.at(STATE).parent.is_symlink() and not self.at(STATE).parent.exists():
                raise Refused(f"/{STATE} is behind a link that leads nowhere: the copy would be empty")
            return False
        files = state_files(source)
        target = self.at(STATE_COPY)
        next_target = target.with_name(target.name + ".new")
        shutil.rmtree(next_target, ignore_errors=True)
        next_target.mkdir(parents=True, mode=0o700)
        for name, path in files.items():
            self.write(next_target / name, path.read_bytes(), 0o600)
        shutil.rmtree(target, ignore_errors=True)
        next_target.rename(target)
        return True

    def restore_copy(self) -> None:
        """Puts the copied files back with the owner the server had; files made since stay."""
        # The server writes in this folder and this runs as root: a link it left there is not written through.
        if self.at(STATE).is_symlink():
            raise Refused(f"/{STATE} is a link: nothing of the copy was written")
        data = self.at(STATE).resolve()
        folder_owner = data.stat()
        for name, path in state_files(self.at(STATE_COPY)).items():
            target = data / name
            if any(parent.is_symlink() for parent in target.parents if parent != data and data in parent.parents):
                raise Refused(f"{target} is behind a link: it was not written")
            owner = target.lstat() if target.is_file() and not target.is_symlink() else folder_owner
            self.write(target, path.read_bytes(), 0o600)
            if self.live:
                os.chown(target, owner.st_uid, owner.st_gid, follow_symlinks=False)

    def restore_state(self, with_data: bool = False) -> bool:
        """Puts back what the journal remembers; False when there is no journal. The copy of the state is only put back
        by the run that took it: later the server may have written what must not be lost."""
        try:
            state = json.loads(self.at(JOURNAL).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return False
        except (OSError, ValueError) as error:
            raise Refused(f"/{JOURNAL} cannot be read: check /opt/synwave by hand, then remove it") from error
        for component, entry in state["installed"].items():
            self.point(component, entry["folder"])
        if state["node"]:
            self.switch("node", state["node"])
        # An analyzer this upgrade brought: stopped and forgotten while its unit file is still there.
        if state["files"].get(ANALYZER_UNIT, "") is None and self.at(ANALYZER_UNIT).is_file():
            self.command(["systemctl", "disable", "--now", "synwave-analyzer.service"])
        if "analyzer" not in state["installed"] and self.at("opt/synwave/analyzer").is_symlink():
            self.at("opt/synwave/analyzer").unlink()
        for place, data in state["files"].items():
            if data is None:
                self.at(place).unlink(missing_ok=True)
            elif isinstance(data, dict):
                self.at(place).unlink(missing_ok=True)
                os.symlink(data["link"], self.at(place))
            else:
                self.write(self.at(place), base64.b64decode(data), 0o600 if place == KEY else 0o644)
        self.write(self.at(INSTALLED), json.dumps(state["installed"]).encode(), 0o644)
        self.command(["systemctl", "daemon-reload"])
        if with_data and state.get("data"):
            self.command(["systemctl", "stop", "synwave-server.service"])
            self.restore_copy()
        for unit in ("synwave-server.service", "synwave-web.service", "synwave-analyzer.service"):
            if unit in state["running"]:
                self.restart(unit)
            elif unit != "synwave-analyzer.service":
                self.command(["systemctl", "stop", unit])
        self.at(JOURNAL).unlink()
        return True

    def unpack(self, package: dict) -> str:
        folder = f"{package['component']}-{package['version']}"
        target = self.at(f"opt/synwave/releases/{folder}")
        next_target = target.with_name(folder + ".new")
        shutil.rmtree(next_target, ignore_errors=True)
        for name, data in package["files"]:
            self.write(next_target.joinpath(*name.split("/")), data, 0o644)
        if package["component"] == "server":
            self.command([self.npm(), "ci", "--omit=dev", "--ignore-scripts", "--no-audit", "--no-fund"], cwd=next_target)
        shutil.rmtree(target, ignore_errors=True)
        next_target.rename(target)
        return folder

    def certificate(self) -> None:
        o = self.options
        folder = self.at("etc/synwave/tls")
        certificate, key = self.at(CERTIFICATE), self.at(KEY)
        if o.tls_cert:
            self.write(certificate, Path(o.tls_cert).read_bytes(), 0o644)
            self.write(key, Path(o.tls_key).read_bytes(), 0o600)
        elif not (certificate.exists() and key.exists()):
            folder.mkdir(parents=True, exist_ok=True)
            try:
                ipaddress.IPv4Address(o.public_host)
                kind = "IP"
            except ValueError:
                kind = "DNS"
            # Made beside and then named: a cut run leaves no half file to be taken for the certificate.
            new_certificate, new_key = folder / "server.crt.new", folder / "server.key.new"
            done = run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-days", "825",
                        "-subj", f"/CN={o.public_host[:64]}", "-addext", f"subjectAltName={kind}:{o.public_host}",
                        # For this server only: it cannot sign other certificates, even once a browser is told to trust it.
                        "-addext", "basicConstraints=critical,CA:FALSE", "-addext", "extendedKeyUsage=serverAuth",
                        "-keyout", str(new_key), "-out", str(new_certificate)])
            if done.returncode != 0:
                raise Refused("openssl could not make the certificate: " + done.stderr.decode(errors="replace").strip())
            os.chmod(new_key, 0o600)
            os.chmod(new_certificate, 0o644)
            os.replace(new_key, key)
            os.replace(new_certificate, certificate)

    def first_administrator(self) -> None:
        """A random token made here, only on the first install; the server gets its digest and root keeps the token."""
        security = self.at("etc/synwave/security.json")
        if security.exists():
            return
        token = secrets.token_urlsafe(32)
        self.write(self.at("etc/synwave/first-admin-token"), f"{token}\n".encode(), 0o600)
        entry = {"actor": "admin", "role": "administrator", "token_sha256": hashlib.sha256(token.encode()).hexdigest()}
        self.write(security, (json.dumps({"tokens": [entry]}) + "\n").encode(), 0o600)

    def apply(self, packages: list[dict]) -> None:
        os.umask(0o022)
        self.write(self.at("opt/synwave/.synwave-install"), b"SYNWAVE\n", 0o644)
        known = self.installed()
        # Read before the units are written again.
        if not self.options.node_archive:
            self.options.node = self.node()
        # Everything that can fail (unpacking, dependencies, certificate) happens before a link moves.
        if self.new_node:
            self.unpack_node()
        fresh = [(package, self.unpack(package)) for package in packages if not package["keep"]]
        before = self.fingerprint()
        upgrade = bool(known)
        previous_node = self.node_link()
        if upgrade:
            self.remember_state(known)
        try:
            self.certificate()
            if upgrade and any(package["component"] == "server" for package, _ in fresh):
                self.keep_state()
            self.activate(packages, fresh, dict(known))
        except BaseException as error:
            if upgrade:
                self.restore_state(with_data=True)
                raise Refused(f"{error}; the previous installation is back") from error
            raise
        self.at(JOURNAL).unlink(missing_ok=True)
        if before and self.fingerprint() != before:
            print("[synwave] the certificate changed: every screen has to be paired again")
        if self.new_node:
            keep = {self.new_node, previous_node}
            for folder in self.at("opt/synwave").glob("node-v*"):
                if folder.name not in keep:
                    shutil.rmtree(folder, ignore_errors=True)

    def fingerprint(self) -> list[str] | None:
        try:
            return fingerprint_lines(certificate_der(self.at(CERTIFICATE).read_bytes()))
        except (OSError, Refused):
            return None

    def keep_state(self) -> None:
        """Stops the server when this run starts it again, so that the files do not change while they are copied."""
        journal = json.loads(self.at(JOURNAL).read_text(encoding="utf-8"))
        if (self.options.start or self.options.https) and "synwave-server.service" in journal["running"]:
            self.command(["systemctl", "stop", "synwave-server.service"])
        if self.copy_state():
            journal["data"] = True
            self.write(self.at(JOURNAL), json.dumps(journal).encode(), 0o600)

    def activate(self, packages: list[dict], fresh: list[tuple[dict, str]], known: dict) -> None:
        """The changes a running machine sees: the links, the units and the services."""
        if self.new_node:
            self.switch("node", self.new_node)
            self.tool_node = None
        with_analyzer = "analyzer" in known or any(p["component"] == "analyzer" for p in packages)
        for source, place, mode in UNITS:
            if with_analyzer or place != ANALYZER_UNIT:
                self.write(self.at(place), self.unit_text(source), mode)
        for name in SETTINGS:
            path = self.at(f"etc/synwave/{name}")
            if not path.exists():
                self.write(path, self.settings_text(name).encode(), 0o644)
        web = self.at("etc/synwave/web.env")
        text = web.read_text(encoding="utf-8")
        if self.web_text(text) != text:
            self.write(web, self.web_text(text).encode(), 0o644)
        current = self.at("etc/synwave/synwave.env")
        text = current.read_text(encoding="utf-8")
        if self.server_keys(text) != text:
            self.write(current, self.server_keys(text).encode(), 0o644)
        self.first_administrator()
        if not self.at(UPDATES_OFF).exists():
            self.update_agent(True)
        self.analyzer_settings(packages)
        if self.analyzer_new_off:
            self.write(self.at(ANALYZER_OFF), b"installed switched off: manage_cm5.py analyzer on switches it on\n", 0o644)
        elif self.options.start_analyzer:
            self.at(ANALYZER_OFF).unlink(missing_ok=True)
        for package, folder in fresh:
            component = package["component"]
            agent = dict(package["files"]).get("dist/update-agent.mjs")
            # An agent installed as a part of its own stays: it is updated by its own package.
            if agent is not None and "agent" not in known:
                self.write(self.at(AGENT), agent, 0o644)
            before = known.get(component)
            entry = {"version": package["version"], "folder": folder}
            if before:
                entry["previous"] = {"version": before["version"], "folder": before["folder"]}
            self.point(component, folder)
            known[component] = entry
        self.keep_os(known)
        # The list of versions is written last: a run that is cut before leaves the old one.
        record = json.dumps(known).encode()
        self.command(["systemctl", "daemon-reload"])
        if self.analyzer and (self.options.start or self.options.https):
            # installed.json still tells what was there before this run.
            self.start_analyzer(known["analyzer"]["version"], asked=self.options.start_analyzer or "analyzer" not in self.installed())
        if self.options.start or self.options.https:
            self.command(["systemctl", "enable", "synwave-server.service"])
            self.restart("synwave-server.service")
            self.watch_requests()
            server = next(package for package in packages if package["component"] == "server")
            if not self.healthy(server["version"]):
                self.write(self.at(INSTALLED), record, 0o644)
                raise Refused("the server did not answer with the new version")
        if self.options.https:
            self.command(["systemctl", "enable", "synwave-web.service"])
            self.restart("synwave-web.service")
            # A started unit may still fail to listen: ask it over HTTPS before saying it is installed.
            if not self.web_healthy():
                self.write(self.at(INSTALLED), record, 0o644)
                raise Refused("Studio over HTTPS does not answer: see journalctl -u synwave-web")
        self.write(self.at(INSTALLED), record, 0o644)

    def keep_os(self, known: dict) -> None:
        """Keeps the files of this release of SYNWAVE-OS under releases/, so that the update agent has a version to
        replace and to go back to."""
        version = source_version()
        if version is None:
            return
        folder = f"os-{version}"
        target = self.at(f"opt/synwave/releases/{folder}")
        before = known.get("os")
        if before and before["version"] == version and target.is_dir():
            return
        for name in OS_FOLDERS:
            for path in sorted((SOURCE / name).rglob("*")):
                if path.is_file() and "__pycache__" not in path.parts:
                    self.write(target / path.relative_to(SOURCE), path.read_bytes(), 0o644)
        self.write(target / "VERSION", f"{version}\n".encode(), 0o644)
        entry = {"version": version, "folder": folder}
        if before:
            entry["previous"] = {"version": before["version"], "folder": before["folder"]}
        self.point("os", folder)
        known["os"] = entry

    def update_agent(self, on: bool) -> None:
        """Whether the agent installs what the server asks for. It only takes packages signed with its own key."""
        path = self.at(AGENT_SETTINGS)
        text = path.read_text(encoding="utf-8")
        line = f"SYNWAVE_AGENT_ENABLED={int(on)}"
        changed, found = re.subn(r"^SYNWAVE_AGENT_ENABLED=.*$", line, text, flags=re.MULTILINE)
        if not found:
            changed = text + ("" if not text or text.endswith("\n") else "\n") + line + "\n"
        if changed != text:
            self.write(path, changed.encode(), 0o644)

    def watch_requests(self) -> None:
        """The units that do what the server cannot: an update and the switch of the analyzer. The update service also
        runs at boot, to undo a run that was cut."""
        self.command(["systemctl", "enable", "synwave-update.service", *PATH_UNITS])
        for unit in PATH_UNITS:
            self.restart(unit)

    def analyzer_settings(self, packages: list[dict]) -> None:
        """The settings of the analyzer, made once from the ones it ships, with the port of this installation."""
        path = self.at(ANALYZER_SETTINGS)
        package = next((p for p in packages if p["component"] == "analyzer"), None)
        if path.exists() or package is None:
            return
        try:
            settings = json.loads(dict(package["files"])["synwave_analyzer/receiver.json"])
            settings.update(listen_host="127.0.0.1", listen_port=ANALYZER_PORT)
        except (ValueError, AttributeError) as error:
            raise Refused(f"{package['name']} has no readable settings") from error
        self.write(path, (json.dumps(settings, indent=2) + "\n").encode(), 0o644)

    def analyzer_port(self) -> int:
        try:
            return int(json.loads(self.at(ANALYZER_SETTINGS).read_text(encoding="utf-8"))["listen_port"])
        except (OSError, ValueError, KeyError, TypeError):
            return ANALYZER_PORT

    def unit_is(self, verb: str, unit: str) -> bool:
        """systemctl is-enabled or is-active; in a staging tree every unit passes for both."""
        return not self.live or run(["systemctl", verb, "--quiet", unit]).returncode == 0

    def start_analyzer(self, version: str, asked: bool = True) -> None:
        """Enables and starts it. Without being asked, one that was disabled stays disabled, and is only started again when
        it is running. An analyzer that does not answer is said, and leaves the rest of SYNWAVE as it is."""
        try:
            if asked or self.unit_is("is-enabled", "synwave-analyzer.service"):
                self.command(["systemctl", "enable", "synwave-analyzer.service"])
            elif not self.unit_is("is-active", "synwave-analyzer.service"):
                print("[synwave] the RF analyzer is disabled and stays so")
                return
            self.restart("synwave-analyzer.service")
        except Refused as error:
            print(f"[synwave] WARNING: the RF analyzer did not start ({error}): see journalctl -u synwave-analyzer")
            return
        if not self.analyzer_healthy(version):
            print("[synwave] WARNING: the RF analyzer does not answer: see journalctl -u synwave-analyzer")

    def analyzer_healthy(self, version: str) -> bool:
        if not self.live:
            return True
        for _ in range(30):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.analyzer_port()}/api/health", timeout=2) as answer:
                    if json.load(answer).get("version") == version:
                        return True
            except (OSError, ValueError):
                pass
            time.sleep(1)
        return False

    def healthy(self, version: str) -> bool:
        if not self.live:
            return True
        for _ in range(30):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{SERVER_PORT}/api/health", timeout=2) as answer:
                    body = json.load(answer)
                if body.get("status") == "ok" and body.get("version") == version:
                    return True
            except (OSError, ValueError):
                pass
            time.sleep(1)
        return False

    def web_healthy(self) -> bool:
        if not self.live:
            return True
        o = self.options
        address = "127.0.0.1" if o.https_bind == "0.0.0.0" else o.https_bind
        # The certificate is not checked here: only that something of this machine answers the health request.
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        for _ in range(30):
            try:
                with urllib.request.urlopen(f"https://{address}:{o.https_port}/api/health", timeout=2, context=context) as answer:
                    if json.load(answer).get("service") == "SYNWAVE-SERVER":
                        return True
            except (OSError, ValueError):
                pass
            time.sleep(1)
        return False


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Install SYNWAVE on a compute module. Without --apply only the plan is printed.")
    p.add_argument("--packages", required=True, help="folder with the signed synwave-server and synwave-studio packages")
    p.add_argument("--public-host", required=True, help="name or address the browser uses for this machine")
    p.add_argument("--public-key", required=True, help="public Ed25519 key of the releases, 64 hexadecimal digits")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--plan", action="store_true", help="print the plan and change nothing (default)")
    mode.add_argument("--apply", action="store_true", help="install or upgrade")
    p.add_argument("--start", action="store_true", help="enable and start the server (this computer only)")
    p.add_argument("--https", action="store_true", help="also enable and start Studio over HTTPS (implies --start)")
    p.add_argument("--https-port", type=int, help=f"port of HTTPS; default: the installed one, else {HTTPS_PORT}")
    p.add_argument("--https-bind", help="address HTTPS listens on, the address of the machine to reach it from the network; default: the installed one, else 127.0.0.1")
    p.add_argument("--tls-cert", help="certificate to use instead of a self-signed one")
    p.add_argument("--tls-key", help="its private key")
    p.add_argument("--start-analyzer", action="store_true",
                   help="switch the RF analyzer (simulation) on; a new installation leaves it off, an upgrade keeps it as it is")
    node = p.add_mutually_exclusive_group()
    node.add_argument("--node", help=f"node program (22.13 or newer) the services use, with npm beside it; default: the installed one, else {NODE}")
    node.add_argument("--node-archive", help="official node-vX.Y.Z-linux-arm64.tar.xz to unpack into /opt/synwave, for SYNWAVE alone")
    p.add_argument("--node-sha256", help="its SHA-256, from SHASUMS256.txt of the same Node.js release")
    p.add_argument("--downgrade", action="store_true", help="allow an older version than the installed one")
    p.add_argument("--root", default="/", help="write into this folder instead of the system and run no system command")
    return p


def main(arguments: list[str] | None = None) -> int:
    installer = Installer(parser().parse_args(arguments))
    try:
        if installer.at(JOURNAL).is_file():
            if not installer.options.apply:
                print("[synwave] a cut run is waiting: --apply first puts the previous installation back")
            else:
                if installer.live and os.geteuid() != 0:
                    raise Refused("--apply needs root")
                installer.restore_state()
                print("[synwave] the previous installation is back after a cut run")
                if installer.at(STATE_COPY).is_dir():
                    print(f"[synwave] the state was not touched; its copy from before an upgrade is in /{STATE_COPY}")
        packages = installer.check()
        for line in installer.plan(packages):
            print(f"[synwave] {line}")
        if not installer.options.apply:
            print("[synwave] plan only: nothing was changed (--apply installs)")
            return 0
        if installer.live and os.geteuid() != 0:
            raise Refused("--apply needs root")
        installer.apply(packages)
        shown = installer.fingerprint()
        if shown:
            print("[synwave] certificate fingerprint (SHA-256), to compare when a screen is paired:")
            for line in shown:
                print(f"[synwave]   {line}")
    except (Refused, OSError) as error:
        print(f"[synwave] ERROR: {error}", file=sys.stderr)
        return 1
    print("[synwave] installed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
