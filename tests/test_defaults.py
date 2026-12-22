# =============================================================================
# SYNWAVE - tests/test_defaults.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class DefaultsTest(unittest.TestCase):
    def test_the_configuration_listens_locally_and_uses_no_broker(self):
        lines = (ROOT / "config" / "synwave.env").read_text(encoding="utf-8").splitlines()
        values = dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))
        self.assertEqual(values["SYNWAVE_HOST"], "127.0.0.1")
        self.assertEqual(values["SYNWAVE_MQTT_URL"], "")

    def test_updates_are_off_and_no_key_is_shipped(self):
        for name in ("update.env", "update-agent.env"):
            text = (ROOT / "config" / name).read_text(encoding="utf-8")
            values = dict(line.split("=", 1) for line in text.splitlines() if line and not line.startswith("#"))
            self.assertEqual(values["SYNWAVE_UPDATE_PUBLIC_KEY"], "")
            for switch in ("SYNWAVE_UPDATE_UPLOAD", "SYNWAVE_UPDATE_GITHUB", "SYNWAVE_AGENT_ENABLED"):
                self.assertEqual(values.get(switch, "0"), "0")

    def test_the_service_is_hardened(self):
        unit = (ROOT / "systemd" / "synwave-server.service").read_text(encoding="utf-8")
        for setting in ("DynamicUser=yes", "NoNewPrivileges=yes", "ProtectSystem=strict"):
            self.assertIn(setting, unit)


if __name__ == "__main__":
    unittest.main()
