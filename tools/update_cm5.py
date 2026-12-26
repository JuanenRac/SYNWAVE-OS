#!/usr/bin/env python3
# =============================================================================
# SYNWAVE - tools/update_cm5.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""Installs or updates SYNWAVE with the latest published releases, checks the result and goes back.

    sudo python3 tools/update_cm5.py --lan --apply         # install, or update what is installed
    sudo python3 tools/update_cm5.py --lan --apply --start-stations --start-analyzer   # and switch the heavy services on
    sudo python3 tools/update_cm5.py --rollback --apply    # back to the version before
    python3 tools/update_cm5.py --check                    # only look at what is installed (changes nothing)

Without --apply it downloads and prints the plan and changes nothing on the machine. It fetches SYNWAVE-SERVER,
SYNWAVE-STUDIO and the installer (SYNWAVE-OS, from its signed package) from their latest releases, not from the main
branch, and on a first installation the latest Node.js 22 (checked against its SHASUMS256.txt). The installer of that release does the work: it
verifies the signature of each package with the key below and puts the previous installation back when the new one does
not answer. The RF analyzer comes with them when its latest release carries a signed wheel: it runs in simulation. After --apply the checks run by
themselves. Nothing here can make the equipment transmit.

It then leaves the DAB+ chain of this computer ready, each part from the signed package of the latest release of its
repository, checked (checksum and signature) before anything of it is run or installed, with nothing compiled here: the
encoder programs of SYNWAVE-ENCODER (no service of their own, there before the stations are set up); the streaming
stations service of SYNWAVE-MUX, set up by the installer of its package (ffmpeg, ODR-AudioEnc, ODR-PadEnc and alsa-utils
from the Debian archive), which the server is pointed at; and the programs of SYNWAVE-TOOLS (command synwave-tools, with
its native receiver synwave-rx). ETI and EDI are its only outputs: there is no radio. A part whose release has no signed
package is refused. A part that cannot be installed is said, the others are installed and the command ends with an error.
--no-dab leaves all three out. ODR stays as the fallback encoder unless --no-odr. --unsigned-dab (off) takes a part
without a signed package from the source of its release and compiles it here, as root: nothing verifies that.

It then installs the programs of SYNWAVE-BROADCAST and SYNWAVE-CONTROL, each from the signed ARM64 package of its latest
release (radio_cm5.py). The first time, their services are enabled and started (synwave-fm, synwave-broadcastd and the
SIMULATED synwave-supervisor); none has a radio output or moves hardware. What was switched off with manage_cm5.py stays
off. A part whose release has no signed package is left out and said. A part that does not stay up is taken back.
--no-broadcast and --no-control leave them out.

The heavy services are not switched on unless asked: a new installation leaves synwave-stations (--start-stations) and the
RF analyzer (--start-analyzer) stopped and disabled, and an update keeps each as it was, on or off.

It also installs NumPy and libfaad2 of the system with apt when they are missing (the RF analyzer and the sound of DAB+ in the
software receiver need them). When that cannot be done, it says so and SYNWAVE is installed all the same.
"""
from __future__ import annotations

import argparse
import ctypes
import ctypes.util
import hashlib
import json
import os
import platform
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request
from pathlib import Path

import install_cm5

OWNER = "JuanenRac"
# The public key of the SYNWAVE releases (docs/synwave-update-key.pem of SYNWAVE-SERVER, in hexadecimal).
PUBLIC_KEY = "9f82f117a95f161e0aed3801250b510f038ca524f43d83624fc1273050c54bf0"
NODE_BASE = "https://nodejs.org/dist/latest-v22.x"
SERVER_PORT = 8470
HTTPS_PORT = 8471
INSTALLED = "/var/lib/synwave-update/installed.json"
WEB_ENV = "/etc/synwave/web.env"
ANALYZER_SETTINGS = "/etc/synwave/analyzer.json"
ANALYZER_OFF = "/etc/synwave/analyzer.off"
ANALYZER_PORT = 8472
CERTIFICATE = "/etc/synwave/tls/server.crt"
SERVER_UNIT = "/etc/systemd/system/synwave-server.service"
STATIONS_UNIT = "/etc/systemd/system/synwave-stations.service"
STATIONS_URL = "http://127.0.0.1:8480"
STATIONS_HOME = "/opt/synwave/dab"
STATIONS_TOKEN = "/etc/synwave/stations-token"
ENCODER_HOME = "/opt/synwave/encoder"
ENCODER_PROGRAMS = ("synwave-encoderd", "synwave-aacenc")
# processor of this computer: (end of the package name, machine number of an ELF program)
PROCESSORS = {"aarch64": ("", 0xB7), "x86_64": ("-amd64", 0x3E)}
TOOLS_HOME = "/opt/synwave/dab-tools"
TOOLS_COMMAND = "/usr/local/bin/synwave-tools"
TOOLS_SCRIPT = f"""#!/bin/sh
# Written by SYNWAVE (tools/update_cm5.py). The programs of SYNWAVE-TOOLS: synwave-tools receiver|inspector|convert|discover ...
[ -n "$1" ] || {{ echo "usage: synwave-tools receiver|inspector|convert|discover [options]" >&2; exit 2; }}
tool="$1"; shift
[ ! -x {TOOLS_HOME}/synwave-rx ] || export SYNWAVE_RX="${{SYNWAVE_RX-{TOOLS_HOME}/synwave-rx}}"
PYTHONPATH={TOOLS_HOME} exec python3 -m "synwave_tools.$tool" "$@"
"""


class Stop(Exception):
    pass


def say(text: str) -> None:
    print(f"[synwave] {text}", flush=True)


def fetch(url: str) -> bytes:
    headers = {"User-Agent": "synwave-update"}
    token = os.environ.get("GITHUB_TOKEN")
    if token and url.startswith("https://api.github.com/"):
        headers["Authorization"] = f"Bearer {token}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=120) as answer:
            return answer.read()
    except (urllib.error.URLError, OSError) as error:
        raise Stop(f"cannot download {url}: {error}") from error


def latest(repository: str) -> tuple[str, dict[str, str]]:
    """(tag, {asset name: address}) of the latest release."""
    data = json.loads(fetch(f"https://api.github.com/repos/{OWNER}/{repository}/releases/latest"))
    tag = str(data["tag_name"])
    if not re.fullmatch(r"v[0-9]+(\.[0-9]+){2,3}", tag):
        raise Stop(f"{repository}: unexpected tag {tag!r}")
    return tag, {asset["name"]: asset["browser_download_url"] for asset in data["assets"]}


def download(url: str, target: Path) -> None:
    part = target.with_name(target.name + ".part")
    part.write_bytes(fetch(url))
    part.replace(target)


def get_packages(work: Path) -> Path:
    """The signed server and Studio packages of the latest releases, alone in one folder."""
    found = {}
    for component in ("server", "studio"):
        tag, assets = latest(f"SYNWAVE-{component.upper()}")
        found[component] = (tag[1:], assets)
    folder = work / f"packages-{found['server'][0]}-{found['studio'][0]}"
    folder.mkdir(parents=True, exist_ok=True)
    for component, (version, assets) in found.items():
        name = f"synwave-{component}-{version}.tgz"
        for wanted in (name, name + ".sha256", name + ".sig"):
            if wanted not in assets:
                raise Stop(f"the release {version} of SYNWAVE-{component.upper()} has no {wanted}")
            download(assets[wanted], folder / wanted)
        say(f"{component} {version} downloaded")
    get_analyzer(folder)
    return folder


def get_analyzer(folder: Path) -> None:
    """The signed wheel of the latest release of the analyzer. A release without one only leaves the analyzer out."""
    try:
        tag, assets = latest("SYNWAVE-RF-ANALYZER")
    except Stop as error:
        say(f"the RF analyzer is left out: {error}")
        return
    name = f"synwave_analyzer-{tag[1:]}-py3-none-any.whl"
    wanted = (name, name + ".sha256", name + ".sig")
    if any(item not in assets for item in wanted):
        say(f"the RF analyzer is left out: SYNWAVE-RF-ANALYZER {tag[1:]} has no signed package yet "
            "(run this again when a later release is out)")
        return
    for item in wanted:
        download(assets[item], folder / item)
    say(f"analyzer {tag[1:]} downloaded")


def get_source(repository: str, work: Path, wanted: str) -> tuple[str, Path]:
    """(version, folder) of the files of a repository at its latest release; wanted is a file that has to be there."""
    tag, _ = latest(repository)
    folder = work / f"{repository.lower()}-{tag[1:]}"
    top = folder / f"{repository}-{tag[1:]}"
    if not (top / wanted).is_file():
        folder.mkdir(parents=True, exist_ok=True)
        archive = folder / "source.tar.gz"
        download(f"https://github.com/{OWNER}/{repository}/archive/refs/tags/{tag}.tar.gz", archive)
        with tarfile.open(archive) as tar:
            tar.extractall(folder, filter="data")
    if not (top / wanted).is_file():
        raise Stop(f"{repository} {tag[1:]} has no {wanted} yet (run this again when a later release is out)")
    return tag[1:], top


def signed_package(part: str, repository: str, work: Path, suffix: str = "") -> tuple[str, Path] | None:
    """(version, folder) of the files of the signed package of a part in the latest release, unpacked afresh; None when
    that release has none. A package with a wrong signature is always refused."""
    tag, assets = latest(repository)
    version = tag[1:]
    name = f"synwave-{part}-{version}{suffix}.tgz"
    wanted = (name, name + ".sha256", name + ".sig")
    if any(item not in assets for item in wanted):
        return None
    folder = work / f"package-{part}-{version}"
    shutil.rmtree(folder, ignore_errors=True)  # nothing of an earlier run is run
    folder.mkdir(parents=True)
    for item in wanted:
        download(assets[item], folder / item)
    archive = (folder / name).read_bytes()
    digest = hashlib.sha256(archive).hexdigest()
    signature = (folder / (name + ".sig")).read_text(encoding="ascii", errors="replace").strip()
    if (folder / (name + ".sha256")).read_text(encoding="ascii", errors="replace").split()[:1] != [digest] \
            or not re.fullmatch(r"[0-9a-f]{128}", signature) or not install_cm5.signature_ok(
                PUBLIC_KEY, f"synwave-pkg/1|{part}|{version}|{digest}".encode(), bytes.fromhex(signature)):
        raise Stop(f"{name} does not match its .sha256 and signature: nothing was run")
    top = folder / "files"
    try:
        for member, data in install_cm5.members(archive):
            target = top.joinpath(*member.split("/"))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    except install_cm5.Refused as error:
        raise Stop(f"{name}: {error}") from error
    say(f"{part} {version}, signature verified")
    return version, top


def get_installer(work: Path, unsigned: bool = False) -> Path:
    """The files of SYNWAVE-OS of its latest release, from its signed package: they are run as root. A release without
    one is refused; unsigned takes its source instead. A package with a wrong signature is always refused."""
    found = signed_package("os", "SYNWAVE-OS", work)
    if found is None:
        if not unsigned:
            raise Stop("the latest release of SYNWAVE-OS has no signed package: nothing was run "
                       "(--unsigned-installer takes its source instead, which nothing verifies)")
        version, top = get_source("SYNWAVE-OS", work, "tools/install_cm5.py")
        say(f"installer SYNWAVE-OS {version} from its source, NOT VERIFIED (--unsigned-installer)")
        return top / "tools"
    top = found[1]
    if not (top / "tools" / "install_cm5.py").is_file():
        raise Stop("the package of SYNWAVE-OS has no tools/install_cm5.py")
    return top / "tools"


def processor() -> tuple[str, int]:
    """(end of the package name, ELF machine) of this computer."""
    found = PROCESSORS.get(platform.machine())
    if found is None:
        raise Stop(f"no packages for {platform.machine()}")
    return found


def is_program(path: Path) -> bool:
    """True when the file is an ELF program of this processor."""
    with path.open("rb") as handle:
        head = handle.read(20)
    return head[:5] == b"\x7fELF\x02" and int.from_bytes(head[18:20], "little") == processor()[1]


def dab_package(part: str, work: Path, needed: tuple[str, ...], programs: tuple[str, ...],
                unsigned: bool) -> tuple[str, Path] | None:
    """(version, folder) of the signed package of a part of the DAB+ chain, with the files it needs. None: there is no
    package that will do and unsigned allows its source; else that is refused."""
    repository = f"SYNWAVE-{part.upper()}"
    found = signed_package(part, repository, work, processor()[0])
    missing = [] if found is None else [name for name in needed if not (found[1] / name).is_file()]
    if found is None or missing:
        if unsigned:
            return None
        what = f"its package has no {missing[0]} yet" if missing else "it has no signed package for this processor"
        raise Stop(f"the latest release of {repository}: {what}; nothing was run (run this again when a later release "
                   "is out; --unsigned-dab takes its source instead, which nothing verifies)")
    for name in programs:
        if not is_program(found[1] / name):
            raise Stop(f"{repository}: {name} is not a program for {platform.machine()}")
    return found


def get_node(work: Path) -> tuple[Path, str]:
    """The latest official Node.js 22 for this processor and its SHA-256."""
    machine = {"aarch64": "arm64", "x86_64": "x64"}.get(platform.machine())
    if machine is None:
        raise Stop(f"no Node.js for {platform.machine()}")
    sums = fetch(f"{NODE_BASE}/SHASUMS256.txt").decode("ascii")
    match = re.search(rf"^([0-9a-f]{{64}})  (node-v22\.[0-9.]+-linux-{machine}\.tar\.xz)$", sums, flags=re.MULTILINE)
    if match is None:
        raise Stop("SHASUMS256.txt of Node.js 22 names no archive for this machine")
    digest, name = match.groups()
    target = work / name
    if not target.is_file() or hashlib.sha256(target.read_bytes()).hexdigest() != digest:
        say(f"downloading {name}")
        download(f"{NODE_BASE}/{name}", target)
    return target, digest


def own_address() -> str:
    """The address this machine uses towards the network; nothing is sent to find it."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 9))
            return probe.getsockname()[0]
        except OSError:
            return socket.gethostname()


def read(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8")
    except OSError:
        return ""


def web_setting(key: str, default: str) -> str:
    found = re.search(rf"^{key}=(.*)$", read(WEB_ENV), flags=re.MULTILINE)
    return found.group(1).strip() if found and found.group(1).strip() else default


# ---------------------------------------------------------------- AAC decoder
def aac_library() -> bool:
    """True when libfaad2 can be loaded."""
    for name in (ctypes.util.find_library("faad"), "libfaad.so.2"):
        if name:
            try:
                ctypes.CDLL(name)
                return True
            except OSError:
                pass
    return False


def apt_get(*arguments: str) -> bool:
    if shutil.which("apt-get") is None:
        return False
    try:
        # A lock held by another apt is waited for a limited time; nothing is asked.
        return subprocess.run(["apt-get", "-o", "DPkg::Lock::Timeout=120", *arguments], check=False, timeout=900,
                              stdin=subprocess.DEVNULL, env={**os.environ, "DEBIAN_FRONTEND": "noninteractive"}).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def install_aac(apply: bool) -> None:
    """libfaad2 for the sound of DAB+ in the software receiver. It never stops the rest."""
    if aac_library():
        say("libfaad2 is there (sound of DAB+)")
        return
    if not apply:
        say("plan: install libfaad2 with apt (sound of DAB+)")
        return
    install = ("install", "-y", "--no-install-recommends", "--no-upgrade", "libfaad2")
    # A machine whose package lists are old or empty needs them read again.
    if apt_get(*install) or (apt_get("update") and apt_get(*install)):
        say("libfaad2 installed (sound of DAB+)")
    else:
        say("libfaad2 could not be installed: no sound of DAB+ in the software receiver until 'sudo apt install libfaad2'")


def install_numpy(apply: bool) -> None:
    """NumPy of the system, without which the installer leaves the RF analyzer out."""
    if subprocess.run(["/usr/bin/python3", "-c", "import numpy"], check=False, capture_output=True).returncode == 0:
        return
    if not apply:
        say("plan: install python3-numpy with apt (RF analyzer)")
        return
    install = ("install", "-y", "--no-install-recommends", "--no-upgrade", "python3-numpy")
    if not (apt_get(*install) or (apt_get("update") and apt_get(*install))):
        say("python3-numpy could not be installed: the RF analyzer is left out")


# ---------------------------------------------------------------- DAB+ chain
def own_folder(component: str, home: str) -> None:
    """A part the update agent installed is a link to one of its releases. This run writes a folder of its own again, and
    the record of the agent no longer speaks for it: the version is read from the folder."""
    link = Path(home)
    if not link.is_symlink():
        return
    copy = link.with_name(link.name + ".new")
    shutil.rmtree(copy, ignore_errors=True)
    shutil.copytree(link.resolve(), copy)
    link.unlink()
    copy.rename(link)
    try:
        known = json.loads(Path(INSTALLED).read_text(encoding="utf-8"))
        if known.pop(component, None) is not None:
            Path(INSTALLED).write_text(json.dumps(known), encoding="utf-8")
    except (OSError, ValueError):
        pass


def unit_state(unit: str) -> tuple[bool, bool]:
    """(enabled, active) of a unit; (False, False) for one that is not there."""
    enabled, active = (subprocess.run(["systemctl", verb, "--quiet", unit], check=False).returncode == 0
                       for verb in ("is-enabled", "is-active"))
    return enabled, active


def put_back(unit: str, before: tuple[bool, bool]) -> None:
    """A unit that its installer enabled and started goes back to not running, or not enabled, as it was."""
    enabled, active = before
    for wanted, verb in ((active, "stop"), (enabled, "disable")):
        if not wanted and subprocess.run(["systemctl", verb, unit], check=False, capture_output=True).returncode != 0:
            raise Stop(f"cannot {verb} {unit}")


def stations_options(script: Path, work: Path, odr: bool) -> list[str]:
    """What this release of the stations installer understands of: our encoder from its release, and no ODR."""
    text = read(str(script))
    options = []
    if "--encoder" in text:
        options += ["--encoder", str(get_source("SYNWAVE-ENCODER", work, "CMakeLists.txt")[1])]
    if not odr:
        if "--no-odr" not in text:
            raise Stop("this release of SYNWAVE-MUX has no --no-odr: it encodes with ODR-AudioEnc")
        options.append("--no-odr")
    return options


def install_stations(work: Path, apply: bool, start: bool = False, odr: bool = True, unsigned: bool = False) -> None:
    """The streaming stations service of SYNWAVE-MUX: multiplexer and the API the server asks. The installer of its
    package starts it; unless start is asked it is left as it was before (a new one: stopped and disabled)."""
    programs = ("synwave-muxd", "libsynwave-leveller.so")
    found = dab_package("mux", work, ("install_stations.sh", "synwave_stations.py", *programs), programs, unsigned)
    if found is None:
        version, top = get_source("SYNWAVE-MUX", work, "tools/install_stations.sh")
        script = top / "tools" / "install_stations.sh"
        say(f"SYNWAVE-MUX {version} from its source, NOT VERIFIED (--unsigned-dab)")
    else:
        version, top = found
        script = top / "install_stations.sh"
    if not apply:
        say(f"plan: DAB+ stations service of SYNWAVE-MUX {version} (multiplexer, ffmpeg, alsa-utils; no radio output)")
        return
    say(f"DAB+ stations service, SYNWAVE-MUX {version}")
    own_folder("mux", STATIONS_HOME)
    options = stations_options(script, work, odr) if found is None else \
        ["--programs", str(top), *([] if odr else ["--no-odr"])]
    before = unit_state("synwave-stations.service")
    try:
        done = subprocess.run(["sh", str(script), *options], check=False, stdin=subprocess.DEVNULL)
    finally:
        if not start and Path(STATIONS_UNIT).is_file():
            put_back("synwave-stations.service", before)
    if done.returncode != 0:
        raise Stop("the stations service was not installed: see the lines above")
    if not start and before != (True, True):
        say("synwave-stations is not switched on: 'sudo python3 tools/manage_cm5.py stations on --apply' (or --start-stations)")
    if Path(STATIONS_HOME).is_dir():  # what the diagnosis reports
        (Path(STATIONS_HOME) / "VERSION").write_text(version + "\n", encoding="utf-8")


def put_program(source: Path, target: Path) -> None:
    """Beside and then in place: a program that is running is not written over."""
    fresh = target.with_name(target.name + ".new")
    shutil.copyfile(source, fresh)
    os.chmod(fresh, 0o755)
    os.replace(fresh, target)


def install_encoder(work: Path, apply: bool, unsigned: bool = False) -> None:
    """The programs of SYNWAVE-ENCODER. No service of their own: the chain and the stations run them."""
    found = dab_package("encoder", work, ENCODER_PROGRAMS, ENCODER_PROGRAMS, unsigned)
    if found is None:
        version, top = get_source("SYNWAVE-ENCODER", work, "CMakeLists.txt")
        say(f"SYNWAVE-ENCODER {version} from its source, NOT VERIFIED (--unsigned-dab)")
    else:
        version, top = found
    if not apply:
        how = "build" if found is None else "install"
        say(f"plan: {how} SYNWAVE-ENCODER {version} into {ENCODER_HOME}, with alsa-utils for its sound card inputs")
        return
    packages = ("alsa-utils",) if found else ("alsa-utils", "cmake", "g++", "make")
    install = ("install", "-y", "--no-install-recommends", "--no-upgrade", *packages)
    if not (apt_get(*install) or (apt_get("update") and apt_get(*install))):
        raise Stop(f"{', '.join(packages)} could not be installed with apt")
    own_folder("encoder", ENCODER_HOME)
    home = Path(ENCODER_HOME)
    built = top
    if found is None:
        built = work / f"build-encoder-{version}"
        shutil.rmtree(built, ignore_errors=True)
        for command in (["cmake", "-S", str(top), "-B", str(built), "-DCMAKE_BUILD_TYPE=Release"],
                        ["cmake", "--build", str(built), "--target", *ENCODER_PROGRAMS, "-j", "2"]):
            if subprocess.run(command, check=False, stdin=subprocess.DEVNULL).returncode != 0:
                raise Stop("the encoder could not be built: see the lines above")
    home.mkdir(parents=True, exist_ok=True)
    for name in ENCODER_PROGRAMS:
        put_program(built / name, home / name)
    (home / "VERSION").write_text(version + "\n", encoding="utf-8")
    if found is None:
        shutil.rmtree(built, ignore_errors=True)


def install_tools(work: Path, apply: bool, unsigned: bool = False) -> None:
    """The programs of SYNWAVE-TOOLS (analyzers, converter, software receiver)."""
    found = dab_package("tools", work, ("synwave_tools/receiver.py",), (), unsigned)
    if found is None:
        version, top = get_source("SYNWAVE-TOOLS", work, "src/synwave_tools/receiver.py")
        say(f"SYNWAVE-TOOLS {version} from its source, NOT VERIFIED (--unsigned-dab)")
        python, native = top / "src" / "synwave_tools", None
    else:
        version, top = found
        python, native = top / "synwave_tools", top / "synwave-rx"
        if not native.is_file():  # an earlier release: the receiver in Python does the work
            native = None
        elif not is_program(native):
            raise Stop(f"SYNWAVE-TOOLS: synwave-rx is not a program for {platform.machine()}")
    if not apply:
        say(f"plan: SYNWAVE-TOOLS {version} into {TOOLS_HOME}, command synwave-tools")
        return
    own_folder("tools", TOOLS_HOME)
    home = Path(TOOLS_HOME)
    shutil.rmtree(home, ignore_errors=True)
    shutil.copytree(python, home / "synwave_tools", ignore=shutil.ignore_patterns("__pycache__"))
    if native is not None:
        put_program(native, home / "synwave-rx")
    (home / "VERSION").write_text(version + "\n", encoding="utf-8")
    command = Path(TOOLS_COMMAND)
    command.parent.mkdir(parents=True, exist_ok=True)
    command.write_bytes(TOOLS_SCRIPT.encode())
    os.chmod(command, 0o755)
    say(f"SYNWAVE-TOOLS {version} installed (command synwave-tools)")


def install_dab(work: Path, apply: bool, start_stations: bool = False, odr: bool = True, unsigned: bool = False) -> list[str]:
    """The parts of the DAB+ chain, each on its own. Returns what could not be installed."""
    os.umask(0o022)
    failed = []
    chosen = {key: value for key, value, default in (("start", start_stations, False), ("odr", odr, True)) if value != default}
    # The encoder first: the stations service finds it in place when it is set up.
    for name, step in (("encoder", install_encoder), ("stations service", install_stations), ("tools", install_tools)):
        try:
            step(work, apply, **(chosen if step is install_stations else {}), **({"unsigned": True} if unsigned else {}))
        except (Stop, OSError, tarfile.TarError, shutil.Error) as error:
            say(f"FAIL {name}: {error}")
            failed.append(name)
    return failed


# ---------------------------------------------------------------- BROADCAST and CONTROL
RADIO = {"broadcast": "SYNWAVE-BROADCAST", "control": "SYNWAVE-CONTROL"}
# (unit, unit file, drop-in of the server that says it is switched on)
RADIO_UNITS = tuple((f"synwave-{name}.service", f"/etc/systemd/system/synwave-{name}.service",
                     f"/etc/systemd/system/synwave-server.service.d/{drop_in}.conf")
                    for name, drop_in in (("fm", "onair"), ("broadcastd", "broadcastd"), ("supervisor", "supervisor")))


def get_radio(work: Path, parts: list[str]) -> tuple[Path, list[str], list[str]]:
    """(folder, parts left out, parts that failed). Only the signed package of a latest release is taken."""
    folder = work / "radio"
    shutil.rmtree(folder, ignore_errors=True)  # nothing of an earlier run is installed
    folder.mkdir(parents=True)
    left, failed = [], []
    for part in parts:
        repository = RADIO[part]
        try:
            tag, assets = latest(repository)
            name = f"synwave-{part}-{tag[1:]}.tgz"
            wanted = (name, name + ".sha256", name + ".sig")
            if any(item not in assets for item in wanted):
                say(f"{part} is left out, its services stay off: {repository} {tag[1:]} has no signed ARM64 package "
                    "(run this again when a later release is out)")
                left.append(part)
                continue
            for item in wanted:
                download(assets[item], folder / item)
            say(f"{part} {tag[1:]} downloaded")
        except (Stop, OSError) as error:
            say(f"FAIL {part}: {error}")
            for item in folder.glob(f"synwave-{part}-*"):
                item.unlink()
            failed.append(part)
    return folder, left, failed


def install_radio(work: Path, tools: Path, apply: bool, parts: list[str]) -> tuple[list[str], list[str]]:
    """(parts left out, parts that could not be installed)."""
    if not parts:
        return [], []
    if not (tools / "radio_cm5.py").is_file():
        say(f"{' and '.join(parts)} left out, their services stay off: this release of SYNWAVE-OS cannot install them yet")
        return parts, []
    folder, left, failed = get_radio(work, parts)
    if len(left) + len(failed) < len(parts):
        command = [sys.executable, str(tools / "radio_cm5.py"), "install", "--packages", str(folder), "--public-key", PUBLIC_KEY]
        if subprocess.run(command + (["--apply"] if apply else []), check=False).returncode != 0:
            failed.append("broadcast or control (see the lines above)")
    return left, failed


def radio_checks() -> list[tuple[bool, str]]:
    """The services of BROADCAST and CONTROL that are on this machine."""
    results: list[tuple[bool, str]] = []
    for unit, place, drop_in in RADIO_UNITS:
        if not Path(place).is_file():
            results.append((True, f"note: {unit} is not installed here"))
        elif not Path(drop_in).is_file():
            results.append((True, f"note: {unit} is switched off (manage_cm5.py)"))
        else:
            state = subprocess.run(["systemctl", "is-active", unit], capture_output=True, text=True, check=False).stdout.strip()
            results.append((state == "active", f"service {unit}: {state or 'unknown'}"))
    return results


# ---------------------------------------------------------------- checks
def answer(url: str, context: ssl.SSLContext | None = None, token: str = "") -> tuple[int, bytes]:
    try:
        request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"} if token else {})
        with urllib.request.urlopen(request, timeout=5, context=context) as response:
            return response.status, response.read(200_000)
    except urllib.error.HTTPError as error:
        return error.code, b""
    except (OSError, ValueError):
        return 0, b""


def certificate_der(pem: str) -> bytes | None:
    found = re.search(r"-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----", pem, flags=re.DOTALL)
    try:
        return ssl.PEM_cert_to_DER_cert(found.group(0)) if found else None
    except ValueError:
        return None


def served(address: str, port: int) -> bytes | None:
    try:
        return certificate_der(ssl.get_server_certificate((address, port), timeout=5))
    except (OSError, ValueError):
        return None


def listens(address: str, port: int) -> bool:
    try:
        with socket.create_connection((address, port), timeout=3):
            return True
    except OSError:
        return False


def checks() -> list[tuple[bool, str]]:
    results: list[tuple[bool, str]] = []

    def add(good: bool, text: str) -> None:
        results.append((good, text))

    try:
        installed = json.loads(read(INSTALLED))
        server, studio = installed["server"]["version"], installed["studio"]["version"]
    except (ValueError, KeyError, TypeError):
        return [(False, f"SYNWAVE is not installed here ({INSTALLED} cannot be read)")]
    add(True, f"installed: server {server}, studio {studio}")
    for unit in ("synwave-server.service", "synwave-web.service"):
        state = subprocess.run(["systemctl", "is-active", unit], capture_output=True, text=True, check=False).stdout.strip()
        add(state == "active", f"service {unit}: {state or 'unknown'}")
    host = web_setting("SYNWAVE_WEB_HOST", "127.0.0.1")
    port = int(web_setting("SYNWAVE_WEB_PORT", str(HTTPS_PORT)))
    local = "127.0.0.1" if host == "0.0.0.0" else host
    add(listens("127.0.0.1", SERVER_PORT), f"port 127.0.0.1:{SERVER_PORT} (server)")
    add(listens(local, port), f"port {host}:{port} (HTTPS)")
    status, body = answer(f"http://127.0.0.1:{SERVER_PORT}/api/health")
    try:
        health = json.loads(body)
    except ValueError:
        health = {}
    add(status == 200 and health.get("version") == server, f"server health: {health.get('status')} {health.get('version')}")
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE  # the certificate is compared with the file below
    base = f"https://{local}:{port}"
    status, _ = answer(f"{base}/api/health", context)
    add(status == 200, f"HTTPS health: {status or 'no answer'}")
    add(served(local, port) is not None and served(local, port) == certificate_der(read(CERTIFICATE)),
        "HTTPS presents the certificate of this machine")
    status, body = answer(f"{base}/", context)
    add(status == 200 and b"<!doctype html" in body.lower(), f"Studio answers: {status or 'no answer'}")
    status, _ = answer(f"{base}/api/v1/telemetry", context)
    add(status == 401, f"reading without signing in is refused: {status or 'no answer'}")
    if "analyzer" in installed:
        for good, text in analyzer_checks(installed["analyzer"]["version"]):
            add(good, text)
    for good, text in dab_checks():
        add(good, text)
    for good, text in radio_checks():
        add(good, text)
    if host.startswith("127."):
        add(True, "note: HTTPS listens on this machine only (--lan opens it to the network)")
    return results


def analyzer_checks(version: str) -> list[tuple[bool, str]]:
    if Path(ANALYZER_OFF).is_file():
        return [(True, "note: the RF analyzer is switched off (manage_cm5.py analyzer on)")]
    state = subprocess.run(["systemctl", "is-active", "synwave-analyzer.service"], capture_output=True, text=True,
                           check=False).stdout.strip()
    if state != "active" and unit_state("synwave-analyzer.service") == (False, False):
        return [(True, "note: the RF analyzer is disabled (manage_cm5.py analyzer on)")]
    try:
        port = int(json.loads(read(ANALYZER_SETTINGS))["listen_port"])
    except (ValueError, KeyError, TypeError):
        port = ANALYZER_PORT
    status, body = answer(f"http://127.0.0.1:{port}/api/health")
    _, reading = answer(f"http://127.0.0.1:{port}/api/v1/analyzer")
    try:
        health, summary = json.loads(body), json.loads(reading)
    except ValueError:
        health, summary = {}, {}
    return [(state == "active", f"service synwave-analyzer.service: {state or 'unknown'}"),
            (status == 200 and health.get("version") == version, f"RF analyzer health: {health.get('version')}"),
            # None before the first block is measured.
            (summary.get("simulated", False) in (True, None), "RF analyzer in simulation")]


def dab_checks() -> list[tuple[bool, str]]:
    """What is there of the DAB+ chain; a part that was never installed is only noted."""
    results: list[tuple[bool, str]] = []
    if not Path(STATIONS_UNIT).is_file():
        results.append((True, "note: the DAB+ stations service is not installed here"))
    elif unit_state("synwave-stations.service") == (False, False):
        results.append((True, "note: the DAB+ stations service is installed and switched off (manage_cm5.py stations on)"))
    else:
        state = subprocess.run(["systemctl", "is-active", "synwave-stations.service"], capture_output=True, text=True,
                               check=False).stdout.strip()
        results.append((state == "active", f"service synwave-stations.service: {state or 'unknown'}"))
        token = read(STATIONS_TOKEN).strip()
        if token:
            status = 0
            for _ in range(20):
                status, _body = answer(f"{STATIONS_URL}/levels", token=token)
                if status == 200:
                    break
                time.sleep(1)
            results.append((status == 200, f"stations service answers: {status or 'no answer'}"))
        else:
            results.append((True, "note: the key of the stations service is read with sudo only"))
        environment = subprocess.run(["systemctl", "show", "-p", "Environment", "synwave-server.service"], capture_output=True,
                                     text=True, check=False).stdout
        results.append((f"SYNWAVE_STATIONS_URL={STATIONS_URL}" in environment, "the server is pointed at the stations service"))
    if Path(ENCODER_HOME).is_dir():
        good = all(os.access(Path(ENCODER_HOME) / name, os.X_OK) for name in ENCODER_PROGRAMS)
        results.append((good, f"encoder programs {read(ENCODER_HOME + '/VERSION').strip()} in {ENCODER_HOME}"))
    if Path(TOOLS_HOME).is_dir():
        done = subprocess.run([TOOLS_COMMAND, "receiver", "--help"], capture_output=True, check=False)
        results.append((done.returncode == 0, f"synwave-tools {read(TOOLS_HOME + '/VERSION').strip()}"))
    return results


def check_and_report() -> bool:
    results = checks()
    for good, text in results:
        say(f"{'ok  ' if good else 'FAIL'} {text}")
    failed = sum(1 for good, _ in results if not good)
    say(f"CHECK=FAIL ({failed})" if failed else "CHECK=PASS")
    return failed == 0


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Install or update SYNWAVE from the latest releases. Without --apply nothing is changed.")
    p.add_argument("--apply", action="store_true", help="do it (needs root)")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--rollback", action="store_true", help="go back to the version that ran before")
    mode.add_argument("--check", action="store_true", help="only check what is installed")
    p.add_argument("--no-dab", action="store_true", help="leave out the DAB+ stations service, the encoder and the tools")
    p.add_argument("--no-broadcast", action="store_true", help="leave out SYNWAVE-BROADCAST (synwave-fm, synwave-broadcastd)")
    p.add_argument("--no-control", action="store_true", help="leave out SYNWAVE-CONTROL (the SIMULATED supervisor)")
    p.add_argument("--start-stations", action="store_true",
                   help="switch the DAB+ stations service on (encoder and multiplexer); else it stays as it is, a new one off")
    p.add_argument("--start-analyzer", action="store_true",
                   help="switch the RF analyzer (simulation) on; else it stays as it is, a new one off")
    p.add_argument("--no-odr", action="store_true", help="do not install ODR-AudioEnc and ODR-PadEnc, the fallback encoder")
    p.add_argument("--lan", action="store_true", help="Studio answers the network, not only this machine")
    p.add_argument("--public-host", help="name or address the browser uses; default: the address of this machine")
    p.add_argument("--work", help="folder for the downloads")
    p.add_argument("--unsigned-installer", action="store_true",
                   help="run the source of a SYNWAVE-OS release that has no signed package (not verified)")
    p.add_argument("--unsigned-dab", action="store_true",
                   help="take a part of the DAB+ chain that has no signed package from its source and compile it here (not verified)")
    return p


def main(arguments: list[str] | None = None) -> int:
    options = parser().parse_args(arguments)
    try:
        if options.check:
            return 0 if check_and_report() else 1
        root = hasattr(os, "geteuid") and os.geteuid() == 0
        if options.apply and not root:
            raise Stop("--apply needs root: run it with sudo")
        work = Path(options.work) if options.work else (
            Path("/var/cache/synwave-install") if root else Path.home() / ".cache" / "synwave-install")
        work.mkdir(parents=True, exist_ok=True)
        tools = get_installer(work, options.unsigned_installer)
        apply = ["--apply"] if options.apply else []
        if options.rollback:
            say("the way back is for the server, Studio, the RF analyzer, BROADCAST and CONTROL; the DAB+ chain stays as it is")
            code = subprocess.run([sys.executable, str(tools / "manage_cm5.py"), "rollback", *apply], check=False).returncode
            if (tools / "radio_cm5.py").is_file():
                radio = subprocess.run([sys.executable, str(tools / "radio_cm5.py"), "rollback", *apply], check=False).returncode
                if radio != 3:  # 3: nothing of theirs to go back to
                    code = radio
            if code == 0 and options.apply:
                return 0 if check_and_report() else 1
            return code
        install_aac(options.apply)
        install_numpy(options.apply)
        command = [sys.executable, str(tools / "install_cm5.py"), "--packages", str(get_packages(work)),
                   "--public-host", options.public_host or own_address(), "--public-key", PUBLIC_KEY, "--https", *apply]
        if options.lan:
            command += ["--https-bind", "0.0.0.0"]
        # An installer of an older release has no such option: it switches the analyzer on by itself.
        if options.start_analyzer and "--start-analyzer" in read(str(tools / "install_cm5.py")):
            command.append("--start-analyzer")
        if not Path(SERVER_UNIT).is_file():
            archive, digest = get_node(work)
            command += ["--node-archive", str(archive), "--node-sha256", digest]
        code = subprocess.run(command, check=False).returncode
        if code != 0:
            return code
        failed = [] if options.no_dab else install_dab(work, options.apply, options.start_stations, not options.no_odr,
                                                       options.unsigned_dab)
        wanted = [part for part, off in (("broadcast", options.no_broadcast), ("control", options.no_control)) if not off]
        left, bad = install_radio(work, tools, options.apply, wanted)
        failed += bad
        if not options.apply:
            return 1 if failed else 0
        good = check_and_report() and not failed
        if not good:
            say(f"to send the state of this machine: sudo python3 {Path(__file__).resolve().parent / 'diagnose_cm5.py'}")
        if failed:
            say(f"not installed: {', '.join(failed)}")
        if left:
            say(f"left out and off, see above: {', '.join(left)}")
        if Path("/etc/synwave/first-admin-token").is_file():
            say("first installation: read the token with 'sudo cat /etc/synwave/first-admin-token', create your user in Studio, "
                "then 'sudo rm /etc/synwave/first-admin-token'")
        return 0 if good else 1
    except (Stop, OSError) as error:
        print(f"[synwave] ERROR: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
