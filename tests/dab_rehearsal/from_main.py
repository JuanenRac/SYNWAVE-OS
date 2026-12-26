#!/usr/bin/env python3
# =============================================================================
# SYNWAVE - tests/dab_rehearsal/from_main.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""The one command with the main branch in place of the releases that are not published yet. Only for the rehearsal:
the packages in /main/packages are signed with a key of the run and the sources are the checkouts in /main/sources."""
import shutil
import sys
from pathlib import Path

sys.path.insert(0, "/work/tools")
import update_cm5  # noqa: E402


def source(repository: str, work: Path, wanted: str) -> tuple[str, Path]:
    top = Path("/main/sources") / repository
    if not (top / wanted).is_file():
        raise update_cm5.Stop(f"{repository} main has no {wanted}")
    return "main", top


def packages(work: Path) -> Path:
    folder = work / "packages"
    shutil.rmtree(folder, ignore_errors=True)
    shutil.copytree("/root/signed", folder)
    return folder


update_cm5.PUBLIC_KEY = Path("/root/public-key").read_text(encoding="ascii").strip()
update_cm5.get_packages = packages
update_cm5.get_source = source
update_cm5.get_installer = lambda work, unsigned=False: Path("/work/tools")
# The published radio packages are signed with the key of the releases, not with the one of this run: they are left out.
update_cm5.get_radio = lambda work, parts: (work / "radio", list(parts), [])
sys.exit(update_cm5.main(sys.argv[1:]))
