#!/usr/bin/env python3
# =============================================================================
# SYNWAVE - tools/install_cm5.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""Installs SYNWAVE-SERVER and SYNWAVE-STUDIO on a Linux arm64 machine that may already run other software.

Without --apply (or with --plan) it only prints what it would do. On a first install it makes the token of the first
administrator on the machine, in /etc/synwave/first-admin-token (root only); it is never printed. It writes under /opt/synwave, /etc/synwave,
/var/lib/synwave-update and its own unit files, creates no user (the services use DynamicUser), never touches the
firewall and starts nothing unless --start or --https is given. Packages have to be signed (see SYNWAVE-INFRA).
"""
from __future__ import annotations

import argparse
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
from pathlib import Path, PurePosixPath

SOURCE = Path(__file__).resolve().parent.parent
SERVER_PORT = 8470
HTTPS_PORT = 8471
# Ports other software of the same machine listens on (HYDRA-UMC, A.R.M.O.R., NEXUSWAVE and the usual web and broker ports).
TAKEN_PORTS = frozenset({80, 443, 1883, 3000, 4840, 5000, 8000, 8081, 8443, 8883, 50090, 50114, SERVER_PORT}
                        | set(range(8090, 8117)) | set(range(18080, 18091)) | {18190, 18443, 18444, 18543, 18883})
NAME = re.compile(r"synwave-(server|studio)-((?:[0-9]{1,6}\.){2,3}[0-9]{1,6})\.tgz")
REQUIRED = {"server": "dist/server.mjs", "studio": "dist/index.html"}
# (file in this repository, place on the machine, mode)
UNITS = (
    ("systemd/synwave-server.service", "etc/systemd/system/synwave-server.service", 0o644),
    ("systemd/synwave-server.service.d/update.conf", "etc/systemd/system/synwave-server.service.d/update.conf", 0o644),
    ("systemd/synwave-server.service.d/security.conf", "etc/systemd/system/synwave-server.service.d/security.conf", 0o644),
    ("systemd/synwave-update.service", "etc/systemd/system/synwave-update.service", 0o644),
    ("systemd/synwave-update.path", "etc/systemd/system/synwave-update.path", 0o644),
    ("systemd/synwave-web.service", "etc/systemd/system/synwave-web.service", 0o644),
    ("tools/synwave_web.mjs", "opt/synwave/web/synwave_web.mjs", 0o644),
)
SETTINGS = ("synwave.env", "update.env", "update-agent.env", "web.env")
UNPACKED_MAX = 200 * 1024 * 1024
# The server runs as a user that does not exist on disk, so systemd hands it a copy of the file only root can read.
DATA_DIR = "/var/lib/synwave/data"
# The path the units of this repository name; --node puts another one in the installed copies.
NODE = "/usr/bin/node"
SECURITY_CREDENTIAL = "/run/credentials/synwave-server.service/security.json"


class Refused(Exception):
    """A reason not to install; nothing has been changed when it is raised before apply()."""


def version_key(version: str) -> tuple[int, ...]:
    parts = [int(part) for part in version.split(".")]
    return tuple(parts + [0] * (4 - len(parts)))


def run(command: list[str]) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(command, capture_output=True, check=False)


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


def read_package(folder: Path, component: str, public_key: str) -> dict:
    """The newest signed package of one component, fully checked."""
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
    files = members(archive)
    names = {name for name, _ in files}
    if REQUIRED[component] not in names:
        raise Refused(f"{path.name} lacks {REQUIRED[component]}")
    if component == "server":
        try:
            stated = json.loads(dict(files)["package.json"])["version"]
        except (KeyError, ValueError, TypeError) as error:
            raise Refused(f"{path.name} has no readable package.json") from error
        if stated != version or "package-lock.json" not in names:
            raise Refused(f"{path.name}: package.json or package-lock.json does not fit the name")
    return {"component": component, "version": version, "name": path.name, "files": files}


class Installer:
    def __init__(self, options: argparse.Namespace):
        self.options = options
        # Which of the two were typed: only those are written over an existing web.env.
        self.given = {key: value for key, value in (("SYNWAVE_WEB_HOST", options.https_bind), ("SYNWAVE_WEB_PORT", options.https_port))
                      if value is not None}
        self.root = Path(options.root).resolve()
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
        """--node, else the one the installed server already uses, else the system's."""
        if self.options.node:
            return self.options.node
        try:
            unit = self.at("etc/systemd/system/synwave-server.service").read_text(encoding="utf-8")
        except OSError:
            return NODE
        found = re.search(r"^ExecStart=(\S+)", unit, flags=re.MULTILINE)
        return found.group(1) if found else NODE

    def npm(self) -> str:
        return str(PurePosixPath(self.node()).parent / "npm")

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
            return json.loads(self.at("var/lib/synwave-update/installed.json").read_text(encoding="utf-8"))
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
        prefix = self.at("opt/synwave")
        if prefix.is_dir() and any(prefix.iterdir()) and not (prefix / ".synwave-install").is_file() and not (prefix / "releases").is_dir():
            raise Refused(f"{prefix} holds something this installer did not put there")
        for _, place, _ in UNITS:
            path = self.at(place)
            if path.is_file() and "SYNWAVE" not in path.read_text(encoding="utf-8", errors="replace").upper():
                raise Refused(f"{path} belongs to something else")
        if not Path(o.packages).is_dir():
            raise Refused(f"{o.packages} is not a folder")
        packages = [read_package(Path(o.packages), component, o.public_key) for component in ("server", "studio")]
        known = self.installed()
        for package in packages:
            entry = known.get(package["component"])
            package["keep"] = bool(entry) and entry["version"] == package["version"]
            if entry and version_key(package["version"]) < version_key(entry["version"]) and not o.downgrade:
                raise Refused(f"{package['component']} {entry['version']} is installed; {package['version']} is older (--downgrade)")
        if self.live:
            self.check_machine()
        return packages

    def check_machine(self) -> None:
        program = self.node()
        node = run([program, "--version"]) if Path(program).is_file() else None
        match = re.match(rb"v(\d+)\.", node.stdout) if node and node.returncode == 0 else None
        if match is None or int(match.group(1)) < 22:
            raise Refused(f"Node.js 22 or newer is needed at {program} (--node names another one)")
        for tool in (self.npm(), "openssl", "systemctl"):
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
        # Studio opens its live channel from this origin, so with --https the server has to know it.
        allowed = re.search(r"^SYNWAVE_ALLOWED_ORIGINS=(.*)$", text, flags=re.MULTILINE)
        if self.options.https and allowed:
            origin = f"https://{self.options.public_host}:{self.options.https_port}"
            origins = [item.strip() for item in allowed.group(1).split(",") if item.strip()]
            if origin not in origins:
                text = text[:allowed.start(1)] + ",".join([*origins, origin]) + text[allowed.end(1):]
        return text

    def plan(self, packages: list[dict]) -> list[str]:
        o = self.options
        lines = []
        for package in packages:
            state = "already installed, kept" if package["keep"] else "signature and checksum verified"
            lines.append(f"{package['component']} {package['version']} from {package['name']} ({state})")
        lines.append(f"Node.js: {self.node()} (the system's own is not changed)")
        lines.append("programs under /opt/synwave (releases/, with the links server and studio)")
        lines += [f"write /{place}" for _, place, _ in UNITS]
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
            lines.append("add the data folder, users file, proxy settings and web origin the server needs to /etc/synwave/synwave.env")
        if self.at("etc/synwave/security.json").exists():
            lines.append("keep the existing /etc/synwave/security.json")
        else:
            lines.append("make the first administrator: /etc/synwave/security.json, its token in /etc/synwave/first-admin-token (root only, never printed)")
        if o.tls_cert:
            lines.append("copy the given certificate and key to /etc/synwave/tls/")
        elif self.at("etc/synwave/tls/server.crt").exists():
            lines.append("keep the existing certificate in /etc/synwave/tls/")
        else:
            lines.append(f"make a self-signed certificate for {o.public_host} in /etc/synwave/tls/")
        lines.append(f"server: 127.0.0.1:{SERVER_PORT}; Studio: https://{o.public_host}:{o.https_port} (listening on {o.https_bind})")
        lines.append("start synwave-server" if o.start or o.https else "start nothing")
        lines.append("enable synwave-web (HTTPS)" if o.https else "HTTPS stays off")
        lines.append("signing in is needed to read any data; updates stay off; firewall untouched")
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
        path = f"{PurePosixPath(self.node()).parent}{os.pathsep}{os.environ.get('PATH', os.defpath)}"
        done = subprocess.run(command, cwd=cwd, check=False, env={**os.environ, "PATH": path})
        if done.returncode != 0:
            raise Refused(f"{' '.join(command)} failed with code {done.returncode}")

    def point(self, component: str, folder: str) -> None:
        link = self.at(f"opt/synwave/{component}")
        next_link = link.with_name(f"{component}.next")
        next_link.unlink(missing_ok=True)
        os.symlink(Path("releases") / folder, next_link, target_is_directory=True)
        os.replace(next_link, link)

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
        certificate, key = folder / "server.crt", folder / "server.key"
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
            done = run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-days", "825",
                        "-subj", f"/CN={o.public_host[:64]}", "-addext", f"subjectAltName={kind}:{o.public_host}",
                        # For this server only: it cannot sign other certificates, even once a browser is told to trust it.
                        "-addext", "basicConstraints=critical,CA:FALSE", "-addext", "extendedKeyUsage=serverAuth",
                        "-keyout", str(key), "-out", str(certificate)])
            if done.returncode != 0:
                raise Refused("openssl could not make the certificate: " + done.stderr.decode(errors="replace").strip())
            os.chmod(key, 0o600)
            os.chmod(certificate, 0o644)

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
        self.options.node = self.node()
        # Everything that can fail (unpacking, dependencies, certificate) happens before a link moves.
        fresh = [(package, self.unpack(package)) for package in packages if not package["keep"]]
        self.certificate()
        for source, place, mode in UNITS:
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
        for package, folder in fresh:
            component = package["component"]
            agent = dict(package["files"]).get("dist/update-agent.mjs")
            if agent is not None:
                self.write(self.at("opt/synwave/update-agent/update-agent.mjs"), agent, 0o644)
            before = known.get(component)
            entry = {"version": package["version"], "folder": folder}
            if before:
                entry["previous"] = {"version": before["version"], "folder": before["folder"]}
            self.point(component, folder)
            known[component] = entry
        self.write(self.at("var/lib/synwave-update/installed.json"), json.dumps(known).encode(), 0o644)
        self.command(["systemctl", "daemon-reload"])
        if self.options.start or self.options.https:
            self.command(["systemctl", "enable", "synwave-server.service"])
            self.command(["systemctl", "restart", "synwave-server.service"])
            server = next(package for package in packages if package["component"] == "server")
            if self.live and not self.healthy(server["version"]):
                self.roll_back(known)
                raise Refused("the server did not answer with the new version; the previous one is back where there was one")
        if self.options.https:
            self.command(["systemctl", "enable", "synwave-web.service"])
            self.command(["systemctl", "restart", "synwave-web.service"])
            # A started unit may still fail to listen: ask it over HTTPS before saying it is installed.
            if self.live and not self.web_healthy():
                raise Refused("installed, but Studio over HTTPS does not answer: see journalctl -u synwave-web")

    def healthy(self, version: str) -> bool:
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

    def roll_back(self, known: dict) -> None:
        for component, entry in known.items():
            previous = entry.get("previous")
            if previous:
                self.point(component, previous["folder"])
                known[component] = previous
        self.write(self.at("var/lib/synwave-update/installed.json"), json.dumps(known).encode(), 0o644)
        self.command(["systemctl", "restart", "synwave-server.service"])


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
    p.add_argument("--node", help=f"node program (22 or newer) the services use, with npm beside it; default: the installed one, else {NODE}")
    p.add_argument("--downgrade", action="store_true", help="allow an older version than the installed one")
    p.add_argument("--root", default="/", help="write into this folder instead of the system and run no system command")
    return p


def main(arguments: list[str] | None = None) -> int:
    installer = Installer(parser().parse_args(arguments))
    try:
        packages = installer.check()
        for line in installer.plan(packages):
            print(f"[synwave] {line}")
        if not installer.options.apply:
            print("[synwave] plan only: nothing was changed (--apply installs)")
            return 0
        if installer.live and os.geteuid() != 0:
            raise Refused("--apply needs root")
        installer.apply(packages)
    except (Refused, OSError) as error:
        print(f"[synwave] ERROR: {error}", file=sys.stderr)
        return 1
    print("[synwave] installed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
