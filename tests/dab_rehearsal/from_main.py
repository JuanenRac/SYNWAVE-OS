#!/usr/bin/env python3
# =============================================================================
# SYNWAVE - tests/dab_rehearsal/from_main.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""The one command with the main branch in place of the releases that are not published yet. Only for the rehearsal:
the packages built from main are signed with a key of the run. The parts of the DAB+ chain are taken, checked and
installed by the code of update_cm5.py as from a release; only where their files are comes from here."""
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, "/work/tools")
import update_cm5  # noqa: E402


PARTS = {"SYNWAVE-MUX": "mux", "SYNWAVE-ENCODER": "encoder", "SYNWAVE-TOOLS": "tools"}
real_download = update_cm5.download


def latest(repository: str) -> tuple[str, dict[str, str]]:
    part = PARTS[repository]
    (package,) = Path("/root/signed").glob(f"synwave-{part}-*.tgz")
    version = re.fullmatch(rf"synwave-{part}-([0-9.]+)\.tgz", package.name).group(1)
    return f"v{version}", {package.name + end: str(package) + end for end in ("", ".sha256", ".sig")}


def download(url: str, target: Path) -> None:
    if url.startswith("https://"):
        real_download(url, target)
    else:
        shutil.copyfile(url, target)


def packages(work: Path) -> Path:
    folder = work / "packages"
    shutil.rmtree(folder, ignore_errors=True)
    shutil.copytree("/root/signed", folder)
    return folder


update_cm5.PUBLIC_KEY = Path("/root/public-key").read_text(encoding="ascii").strip()
update_cm5.get_packages = packages
update_cm5.latest = latest  # everything else that asks for a release is replaced here
update_cm5.download = download
update_cm5.get_installer = lambda work, unsigned=False: Path("/work/tools")
# The published radio packages are signed with the key of the releases, not with the one of this run: they are left out.
update_cm5.get_radio = lambda work, parts: (work / "radio", list(parts), [])
sys.exit(update_cm5.main(sys.argv[1:]))
