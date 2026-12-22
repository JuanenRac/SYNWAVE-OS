# =============================================================================
# SYNWAVE - tests/test_file_limits.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""Exact limits and strict parsing of the shipped configuration and service unit."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / "config" / "synwave.env"
UNIT_FILE = ROOT / "systemd" / "synwave-server.service"
SHIPPED = (ENV_FILE, UNIT_FILE)


def parse_env(text: str) -> dict[str, str]:
    """Strict KEY=VALUE parser: no spaces around the sign, no quotes, no repeats."""
    values: dict[str, str] = {}
    for number, line in enumerate(text.split("\n"), 1):
        if not line or line.startswith("#"):
            continue
        match = re.fullmatch(r"([A-Z][A-Z0-9_]*)=(\S*)", line)
        if match is None:
            raise ValueError(f"line {number}: not a strict KEY=VALUE pair")
        key, value = match.groups()
        if key in values:
            raise ValueError(f"line {number}: {key} is defined twice")
        values[key] = value
    return values


def port_is_valid(text: str) -> bool:
    """A decimal port with no sign, no padding and no spaces, from 1024 to 65535."""
    if not re.fullmatch(r"[1-9][0-9]{0,4}", text):
        return False
    return 1024 <= int(text) <= 65535


class StrictParserTest(unittest.TestCase):
    def test_the_parser_accepts_the_shipped_file(self):
        values = parse_env(ENV_FILE.read_text(encoding="utf-8"))
        self.assertEqual(set(values), {"SYNWAVE_HOST", "SYNWAVE_PORT", "SYNWAVE_MQTT_URL"})

    def test_the_parser_refuses_loose_lines(self):
        for bad in (
            "SYNWAVE_PORT = 8470",
            "SYNWAVE_PORT =8470",
            "SYNWAVE_PORT= 8470",
            "SYNWAVE_PORT",
            "synwave_port=8470",
            "export SYNWAVE_PORT=8470",
            "SYNWAVE_PORT=84 70",
            "SYNWAVE_PORT=8470\r",
            " SYNWAVE_PORT=8470",
            "=8470",
        ):
            with self.subTest(line=bad):
                with self.assertRaises(ValueError):
                    parse_env(bad + "\n")

    def test_the_parser_refuses_a_repeated_key(self):
        with self.assertRaises(ValueError):
            parse_env("SYNWAVE_PORT=8470\nSYNWAVE_PORT=8471\n")

    def test_the_parser_skips_comments_and_blank_lines_only(self):
        self.assertEqual(parse_env(""), {})
        self.assertEqual(parse_env("\n\n# note\n"), {})
        self.assertEqual(parse_env("# note\nSYNWAVE_MQTT_URL=\n"), {"SYNWAVE_MQTT_URL": ""})
        with self.assertRaises(ValueError):
            parse_env("#note\n  # indented comment\n")


class PortLimitTest(unittest.TestCase):
    def test_exact_edges_of_the_valid_range(self):
        self.assertFalse(port_is_valid("1023"))
        self.assertTrue(port_is_valid("1024"))
        self.assertTrue(port_is_valid("65535"))
        self.assertFalse(port_is_valid("65536"))

    def test_the_text_forms_that_are_not_a_plain_port(self):
        for bad in ("", "0", "-1", "+8470", "08470", "8470 ", " 8470", "84.70", "8470\n",
                    "0x2116", "1e4", "NaN", "inf", "true", "٨٤٧٠", "123456"):
            with self.subTest(text=bad):
                self.assertFalse(port_is_valid(bad))

    def test_the_shipped_port_is_a_plain_port(self):
        self.assertTrue(port_is_valid(parse_env(ENV_FILE.read_text(encoding="utf-8"))["SYNWAVE_PORT"]))

    def test_the_shipped_port_is_not_a_well_known_service_port(self):
        port = int(parse_env(ENV_FILE.read_text(encoding="utf-8"))["SYNWAVE_PORT"])
        self.assertNotIn(port, {1883, 3000, 5000, 8000, 8080, 8883, 9000})


class ShippedBytesTest(unittest.TestCase):
    def test_every_file_ends_with_exactly_one_newline(self):
        for path in SHIPPED:
            data = path.read_bytes()
            with self.subTest(file=path.name):
                self.assertTrue(data.endswith(b"\n"))
                self.assertFalse(data.endswith(b"\n\n"))

    def test_lf_only_no_bom_no_tab_no_trailing_space(self):
        for path in SHIPPED:
            data = path.read_bytes()
            with self.subTest(file=path.name):
                self.assertNotIn(b"\r", data)
                self.assertFalse(data.startswith(b"\xef\xbb\xbf"))
                self.assertNotIn(b"\t", data)
                for number, line in enumerate(data.split(b"\n"), 1):
                    self.assertEqual(line, line.rstrip(b" "), f"trailing space on line {number}")

    def test_pure_ascii_and_valid_utf8(self):
        for path in SHIPPED:
            with self.subTest(file=path.name):
                path.read_bytes().decode("ascii")


class ListenAddressTest(unittest.TestCase):
    def test_the_host_is_the_loopback_address_and_not_a_wildcard(self):
        host = parse_env(ENV_FILE.read_text(encoding="utf-8"))["SYNWAVE_HOST"]
        self.assertEqual(host, "127.0.0.1")
        self.assertNotIn(host, {"0.0.0.0", "::", "", "*"})

    def test_the_broker_url_is_empty_by_default(self):
        self.assertEqual(parse_env(ENV_FILE.read_text(encoding="utf-8"))["SYNWAVE_MQTT_URL"], "")


class UnitDirectiveTest(unittest.TestCase):
    def directives(self) -> list[tuple[str, str]]:
        pairs = []
        for line in UNIT_FILE.read_text(encoding="utf-8").split("\n"):
            if not line or line.startswith("#") or line.startswith("["):
                continue
            key, sign, value = line.partition("=")
            self.assertEqual(sign, "=", f"not a directive: {line!r}")
            pairs.append((key, value))
        return pairs

    def test_no_directive_is_repeated(self):
        keys = [key for key, _ in self.directives()]
        self.assertEqual(len(keys), len(set(keys)))

    def test_no_directive_has_padding_or_quotes(self):
        for key, value in self.directives():
            with self.subTest(key=key):
                self.assertEqual(key, key.strip())
                self.assertEqual(value, value.strip())
                self.assertNotIn('"', value)
                self.assertNotIn("'", value)

    def test_every_switch_is_exactly_yes(self):
        for key, value in self.directives():
            if key in {"DynamicUser", "NoNewPrivileges", "PrivateTmp", "ProtectHome"}:
                with self.subTest(key=key):
                    self.assertEqual(value, "yes")
        self.assertEqual(dict(self.directives())["ProtectSystem"], "strict")

    def test_paths_are_absolute_clean_and_stay_out_of_home_and_tmp(self):
        pairs = dict(self.directives())
        paths = [pairs["EnvironmentFile"], *pairs["ExecStart"].split()]
        for path in paths:
            with self.subTest(path=path):
                self.assertTrue(path.startswith("/"))
                self.assertNotIn("..", path.split("/"))
                self.assertNotIn("//", path)
                self.assertFalse(path.startswith(("/home", "/root", "/tmp")))

    def test_the_wanted_by_target_and_the_ordering_are_the_expected_ones(self):
        pairs = dict(self.directives())
        self.assertEqual(pairs["WantedBy"], "multi-user.target")
        self.assertEqual(pairs["After"], "network.target")
        self.assertEqual(pairs["Restart"], "on-failure")

    def test_the_section_headers_are_the_three_expected_ones_in_order(self):
        headers = [line for line in UNIT_FILE.read_text(encoding="utf-8").split("\n") if line.startswith("[")]
        self.assertEqual(headers, ["[Unit]", "[Service]", "[Install]"])


if __name__ == "__main__":
    unittest.main()
