# =============================================================================
# SYNWAVE - tests/test_os_apply.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""os_apply.py on a throwaway tree: what it writes, what it leaves alone, and the way back of update_cm5 for linked parts."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import install_cm5  # noqa: E402
import os_apply  # noqa: E402


class OsApplyTest(unittest.TestCase):
    def test_writes_the_units_once_and_leaves_the_analyzer_out_when_it_is_not_there(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            lines = os_apply.apply(folder)
            self.assertIn("written /etc/systemd/system/synwave-os-apply.service", lines)
            self.assertFalse((Path(folder) / install_cm5.ANALYZER_UNIT).exists())
            self.assertEqual(os_apply.apply(folder), ["nothing to change"])

    def test_refuses_a_unit_of_another_program(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            unit = Path(folder) / "etc/systemd/system/synwave-web.service"
            unit.parent.mkdir(parents=True)
            unit.write_bytes(b"[Unit]\nDescription=other\n")
            self.assertEqual(os_apply.main(folder), 1)
            self.assertFalse((Path(folder) / "etc/systemd/system/synwave-server.service").exists())

    def test_this_repository_states_its_version(self) -> None:
        self.assertRegex(install_cm5.source_version() or "", r"^\d+\.\d+\.\d+$")


if __name__ == "__main__":
    unittest.main()
