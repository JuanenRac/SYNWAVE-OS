# SYNWAVE - tests/test_diagnose_cm5.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
"""The report of the state of a machine: it prints no secret and one broken part does not stop it."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import diagnose_cm5  # noqa: E402

TOKEN = "q7Zk9vJ2mX4bN8cR1tY6wP3sD5fG0hLaQe_uIo-pAsd"


class DiagnoseTest(unittest.TestCase):
    def test_secrets_are_replaced(self) -> None:
        for line in (f"Authorization: Bearer {TOKEN}", f"token={TOKEN}", '"password": "hunter2"', f"key {TOKEN} refused",
                     "stream http://user:hunter2@radio.example/a.mp3", "GET http://radio.example/a?sid=hunter2",
                     "PIN=1234hunter2", f"sha {'a1' * 32}"):
            cleaned = diagnose_cm5.redact(line)
            self.assertIn("***", cleaned, line)
            for secret in (TOKEN, "hunter2", "a1" * 32):
                self.assertNotIn(secret, cleaned, line)

    def test_ordinary_lines_stay(self) -> None:
        for line in ("synwave-server active/running, at boot: enabled, restarts: 0",
                     "/var/lib/synwave-update/installed.json cannot be read",
                     "port 127.0.0.1:8470 (server)", "installed: server 0.0.7, studio 0.0.6"):
            self.assertEqual(diagnose_cm5.redact(line), line)

    def test_a_broken_part_does_not_stop_the_report(self) -> None:
        def broken() -> list[str]:
            raise ValueError("boom")

        with mock.patch.object(diagnose_cm5, "SECTIONS", (("one", broken), ("two", lambda: [f"token={TOKEN}"]))):
            text = diagnose_cm5.report()
        self.assertIn("could not be read: ValueError: boom", text)
        self.assertIn("token=***", text)
        self.assertNotIn(TOKEN, text)
        self.assertTrue(text.endswith("== end"))

    def test_the_settings_part_says_what_is_switched(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            lines = diagnose_cm5.settings(str(root))
            self.assertIn("firewall: off", lines)
            self.assertIn("update agent: not switched off here", lines)
            self.assertIn("Debian packages from Studio: no order so far, or its report cannot be read", lines)
            report = root / diagnose_cm5.system_update.REPORT
            report.parent.mkdir(parents=True)
            report.write_text('{"state": "failed", "error": "apt_failed", "reboot_required": true, "log": ["token=x"]}',
                              encoding="utf-8")
            off = root / diagnose_cm5.install_cm5.UPDATES_OFF
            off.parent.mkdir(parents=True, exist_ok=True)
            off.write_text("x", encoding="utf-8")
            lines = diagnose_cm5.settings(str(root))
        self.assertIn("update agent: switched off here (manage_cm5.py)", lines)
        self.assertIn("Debian packages from Studio, last order: failed (apt_failed), a restart of the machine is asked for", lines)

    def test_the_stations_show_no_address(self) -> None:
        body = (b'{"chain":{"state":"running"},"output":true,"capacity":{"used":96,"total":864},"on_air_rf":false,'
                b'"stations":[{"id":1,"url":"http://radio.example/x","on_air":"main","mux_input":"ok","alarms":[]}]}')
        with mock.patch.object(diagnose_cm5.update_cm5, "read", lambda path: "t"), \
                mock.patch.object(diagnose_cm5.update_cm5, "answer", lambda url, token="": (200, body)):
            lines = diagnose_cm5.stations()
        self.assertEqual(lines[1], "station 1: main, input ok")
        self.assertNotIn("radio.example", "\n".join(lines))

    def test_the_whole_report_runs_on_any_machine(self) -> None:
        text = diagnose_cm5.report()
        for title, _ in diagnose_cm5.SECTIONS:
            self.assertIn(f"== {title}", text)


if __name__ == "__main__":
    unittest.main()
