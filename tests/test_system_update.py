# =============================================================================
# SYNWAVE - tests/test_system_update.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""system_update.py with apt played by a function: the list, the upgrade of that list only and what is refused."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import system_update  # noqa: E402

LINES = "Inst openssl [3.0-1] (3.0-2 Debian:13.1/stable [arm64])\nInst linux-image-new (6.12 Raspberry Pi [arm64])\n"


def played(simulation: str, calls: list[tuple[str, ...]]):
    def run(*arguments: str) -> tuple[int, str]:
        calls.append(arguments)
        return 0, simulation if "-s" in arguments else "ok"
    return run


class SystemUpdateTest(unittest.TestCase):
    def test_lists_and_upgrades_only_the_list_that_was_seen(self) -> None:
        calls: list[tuple[str, ...]] = []
        listed = system_update.do({"action": "list"}, run=played(LINES, calls))
        self.assertEqual([p["name"] for p in listed["packages"]], ["linux-image-new", "openssl"])
        self.assertNotIn(("-y", "upgrade", "--with-new-pkgs"), calls)
        other = system_update.do({"action": "upgrade", "digest": "0" * 64}, run=played(LINES, calls))
        self.assertEqual(other["error"], "plan_changed")
        done = system_update.do({"action": "upgrade", "digest": listed["digest"]}, run=played(LINES, calls))
        self.assertEqual((done["state"], calls[-1]), ("done", ("-y", "upgrade", "--with-new-pkgs")))

    def test_refuses_a_new_release_of_the_distribution(self) -> None:
        calls: list[tuple[str, ...]] = []
        lines = "Inst base-files [13.2] (14 Debian:14/stable [arm64])\n"
        listed = system_update.do({"action": "list"}, run=played(lines, calls))
        self.assertEqual(listed["blocked"], "new_distribution")
        refused = system_update.do({"action": "upgrade", "digest": listed["digest"]}, run=played(lines, calls))
        self.assertEqual(refused["error"], "new_distribution")

    def test_takes_only_the_orders_it_knows_and_only_once(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            request = Path(folder) / system_update.REQUEST
            request.parent.mkdir(parents=True)
            for order in ({"action": "dist-upgrade"}, {"action": "upgrade", "digest": "x"}):
                request.write_text(json.dumps(order))
                self.assertIsNone(system_update.take(request))
                self.assertFalse(request.exists())


if __name__ == "__main__":
    unittest.main()
