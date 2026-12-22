# =============================================================================
# SYNWAVE - tests/test_service_contract.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""The shipped configuration and the service unit agree with each other and stay safe."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / "config" / "synwave.env"
UNIT_FILE = ROOT / "systemd" / "synwave-server.service"


def env_pairs() -> list[tuple[str, str]]:
    pairs = []
    for number, line in enumerate(ENV_FILE.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        if "=" not in line:
            raise AssertionError(f"line {number} of synwave.env is not KEY=VALUE")
        key, value = line.split("=", 1)
        pairs.append((key, value))
    return pairs


def unit_sections() -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {}
    current = ""
    for line in UNIT_FILE.read_text(encoding="utf-8").splitlines():
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        header = re.fullmatch(r"\[(\w+)\]", text)
        if header:
            current = header.group(1)
            sections[current] = []
        else:
            sections[current].append(text)
    return sections


class ServiceContractTest(unittest.TestCase):
    def test_every_key_is_prefixed_and_unique(self):
        keys = [key for key, _ in env_pairs()]
        self.assertTrue(keys)
        self.assertEqual(len(keys), len(set(keys)), "a key is defined twice")
        for key in keys:
            self.assertRegex(key, r"^SYNWAVE_[A-Z0-9_]+$")

    def test_the_port_is_a_valid_unprivileged_number(self):
        port = dict(env_pairs())["SYNWAVE_PORT"]
        self.assertRegex(port, r"^[0-9]+$")
        self.assertTrue(1024 <= int(port) <= 65535)

    def test_the_shipped_file_holds_no_secret(self):
        for key, value in env_pairs():
            if re.search(r"(PASSWORD|SECRET|TOKEN|KEY)", key):
                self.assertEqual(value, "", f"{key} must not carry a value in the shipped file")
        self.assertNotRegex(dict(env_pairs())["SYNWAVE_MQTT_URL"], r"@")

    def test_the_unit_reads_the_file_that_is_shipped(self):
        service = unit_sections()["Service"]
        reads = [line.split("=", 1)[1] for line in service if line.startswith("EnvironmentFile=")]
        self.assertEqual(len(reads), 1)
        self.assertEqual(Path(reads[0]).name, ENV_FILE.name)
        self.assertFalse(reads[0].startswith("-"), "a missing configuration must stop the service, not be ignored")

    def test_the_unit_has_its_three_sections_and_an_absolute_start_command(self):
        sections = unit_sections()
        self.assertEqual(set(sections), {"Unit", "Service", "Install"})
        start = [line for line in sections["Service"] if line.startswith("ExecStart=")]
        self.assertEqual(len(start), 1)
        words = start[0].split("=", 1)[1].split()
        self.assertTrue(len(words) >= 2)
        for word in words:
            self.assertTrue(word.startswith("/"), "the command and its script are absolute paths")

    def test_the_service_never_runs_as_root_and_is_isolated(self):
        service = unit_sections()["Service"]
        self.assertNotIn("User=root", service)
        self.assertNotIn("DynamicUser=no", service)
        for setting in ("ProtectHome=yes", "PrivateTmp=yes", "Restart=on-failure"):
            self.assertIn(setting, service)


if __name__ == "__main__":
    unittest.main()
