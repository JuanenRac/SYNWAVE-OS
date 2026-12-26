# =============================================================================
# SYNWAVE - tests/test_system.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""The optional system settings, on a staging tree, and the "ready" message of the services with a stand-in systemd."""
import contextlib
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))
import manage_cm5  # noqa: E402
import system_cm5  # noqa: E402
import test_installer  # noqa: E402

POSIX = os.name == "posix" and shutil.which("openssl")


@unittest.skipUnless(POSIX, "the tools are for Linux and need openssl")
class SystemTest(unittest.TestCase):
    package = test_installer.InstallerTest.package
    run_installer = test_installer.InstallerTest.run_installer

    def setUp(self):
        test_installer.InstallerTest.setUp(self)
        self.assertEqual(self.run_installer("--apply", "--https")[0], 0)
        os.environ.pop("SSH_CONNECTION", None)

    def system(self, *arguments: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = system_cm5.main([*arguments, "--root", str(self.root)])
        return code, out.getvalue()

    def tree(self) -> dict[str, bytes]:
        return {p.relative_to(self.root).as_posix(): p.read_bytes() for p in self.root.rglob("*")
                if p.is_file() and not p.is_symlink()}

    def read(self, place: str) -> str:
        return (self.root / place).read_text(encoding="utf-8")

    def test_the_installer_switches_none_of_them_on(self):
        code, out = self.system("status")
        self.assertEqual(code, 0, out)
        self.assertEqual(out.count(": off"), 4, out)
        for place in (system_cm5.FIREWALL, system_cm5.VPN_STATE, system_cm5.CHRONY, system_cm5.drop_in("synwave-server.service")):
            self.assertFalse((self.root / place).exists(), place)

    def test_the_owner_of_what_a_link_in_the_history_points_at_is_not_changed(self):
        data = self.root / system_cm5.STATE
        (data / "history").mkdir(parents=True)
        (data / "users.json").write_text("{}", encoding="utf-8")
        outside = self.work / "outside"
        outside.write_text("of the machine", encoding="utf-8")
        (data / "history/readings").symlink_to(outside)
        changed: list[str] = []
        installer = mock.Mock(live=True, at=lambda place: self.root / place)
        with mock.patch.object(system_cm5.shutil, "chown", lambda path, *_: changed.append(str(path))):
            system_cm5.own(installer, "synwave-server")
        self.assertIn(str(data / "users.json"), changed)
        self.assertFalse([path for path in changed if os.path.islink(path)])

    def test_without_apply_nothing_changes(self):
        (self.root / "etc/chrony").mkdir(parents=True)
        before = self.tree()
        for arguments in (("users", "on"), ("firewall", "try", "--allow-from", "192.0.2.0/24"), ("firewall", "off"),
                          ("vpn", "on", "--endpoint", "radio.example"), ("time", "on")):
            code, out = self.system(*arguments)
            self.assertEqual(code, 0, out)
            self.assertIn("plan only", out)
        self.assertEqual(self.tree(), before)

    def test_fixed_users_move_the_state_and_go_back(self):
        private = self.root / system_cm5.PRIVATE_STATE
        (private / "data").mkdir(parents=True)
        (private / "data/users.json").write_text("{}", encoding="utf-8")
        link = self.root / system_cm5.STATE
        link.symlink_to(private, target_is_directory=True)
        code, out = self.system("users", "on", "--apply")
        self.assertEqual(code, 0, out)
        self.assertFalse(link.is_symlink())
        self.assertEqual((link / "data/users.json").read_text(encoding="utf-8"), "{}")
        server = self.read(system_cm5.drop_in("synwave-server.service"))
        for line in ("DynamicUser=no", "User=synwave-server", "StateDirectoryMode=0700"):
            self.assertIn(line + "\n", server)
        self.assertIn("User=synwave-web\n", self.read(system_cm5.drop_in("synwave-web.service")))
        self.assertIn("useradd --system", out)
        self.assertEqual(self.system("users", "on", "--apply")[0], 1)
        # An upgrade keeps them.
        self.assertEqual(self.run_installer("--apply")[0], 0)
        self.assertTrue((self.root / system_cm5.drop_in("synwave-server.service")).is_file())
        self.assertEqual(self.system("users", "off", "--apply")[0], 0)
        self.assertFalse((self.root / system_cm5.drop_in("synwave-server.service")).exists())
        self.assertFalse((self.root / "etc/systemd/system/synwave-web.service.d").exists())
        self.assertTrue((self.root / "etc/systemd/system/synwave-server.service.d/security.conf").is_file())

    def test_the_default_firewall_only_names_the_ports_of_synwave(self):
        code, out = self.system("firewall", "try", "--allow-from", "192.0.2.0/24", "--apply")
        self.assertEqual(code, 0, out)
        rules = self.read(system_cm5.TRIAL)
        self.assertIn("policy accept", rules)
        self.assertNotIn("policy drop", rules)
        self.assertIn("meta nfproto ipv4 ip saddr != { 192.0.2.0/24 } tcp dport 8471 drop", rules)
        self.assertIn("meta nfproto ipv6 tcp dport 8471 drop", rules)
        self.assertNotIn("dport 22", rules)
        # The way back is scheduled before the rules are loaded, and nothing is kept yet.
        self.assertLess(out.index("systemd-run"), out.index("nft -f " + str(self.root)))
        self.assertFalse((self.root / system_cm5.FIREWALL).exists())
        self.assertEqual(self.system("firewall", "confirm", "--apply")[0], 0)
        self.assertEqual(self.read(system_cm5.FIREWALL), rules)
        self.assertIn("ExecStop=", self.read(system_cm5.FIREWALL_UNIT))
        self.assertEqual(self.system("firewall", "off", "--apply")[0], 0)
        self.assertFalse((self.root / system_cm5.FIREWALL).exists())
        self.assertFalse((self.root / system_cm5.FIREWALL_UNIT).exists())
        self.assertEqual(self.system("firewall", "confirm", "--apply")[0], 1)

    def test_the_closed_firewall_asks_about_ssh_and_keeps_what_is_listed(self):
        base = ("firewall", "try", "--closed", "--allow-from", "192.0.2.0/24", "--apply")
        self.assertIn("--ssh-from", self.system(*base)[1])
        with mock.patch.dict(os.environ, {"SSH_CONNECTION": "198.51.100.7 50000 192.0.2.1 22"}):
            code, out = self.system(*base, "--ssh-from", "192.0.2.0/24")
        self.assertEqual(code, 1)
        self.assertIn("you are connected from", out)
        code, out = self.system(*base, "--ssh-from", "192.0.2.5", "--ssh-port", "2222", "--keep-open", "8883/tcp")
        self.assertEqual(code, 0, out)
        rules = self.read(system_cm5.TRIAL)
        for line in ("policy drop", "ip saddr { 192.0.2.5/32 } tcp dport 2222 accept", "tcp dport 8883 accept",
                     "ip saddr { 192.0.2.0/24 } tcp dport 8471 accept", "ct state established,related accept"):
            self.assertIn(line, rules)

    def test_the_firewall_opens_the_discovery_port_only_while_discovery_is_on(self):
        arguments = ("firewall", "try", "--allow-from", "192.0.2.0/24", "--apply")
        closed = (*arguments, "--closed", "--no-ssh")
        chosen = self.root / "var/lib/synwave/data/pairing.json"
        chosen.parent.mkdir(parents=True, exist_ok=True)
        env = self.root / "etc/synwave/synwave.env"
        env.parent.mkdir(parents=True, exist_ok=True)
        kept = env.read_text(encoding="utf-8") if env.exists() else ""
        # As it comes (on), switched off in the settings file, then what was chosen in Studio.
        for setting, text, on in (("", None, True), ("SYNWAVE_DISCOVERY=0\n", None, False),
                                  ("SYNWAVE_DISCOVERY=0\n", '{"pairing": false, "discovery": true}', True),
                                  ("", '{"discovery": false}', False), ("", '{"pairing": true}', True), ("", "not json", False)):
            env.write_text(kept + setting, encoding="utf-8")
            chosen.unlink(missing_ok=True)
            if text is not None:
                chosen.write_text(text, encoding="utf-8")
            for words, rule in ((closed, "ip saddr { 192.0.2.0/24 } udp dport 18546 accept"),
                                (arguments, "meta nfproto ipv4 ip saddr != { 192.0.2.0/24 } udp dport 18546 drop")):
                with self.subTest(setting=setting, text=text, words=words):
                    self.assertEqual(self.system(*words)[0], 0)
                    rules = self.read(system_cm5.TRIAL)
                    self.assertEqual(rule in rules, on, rules)
                    self.assertEqual("18546" in rules, on, rules)

    def test_wrong_firewall_words_are_refused(self):
        for extra in ((), ("--allow-from", "home"), ("--allow-from", "192.0.2.0/24", "--keep-open", "80/tcp"),
                      ("--allow-from", "192.0.2.0/24", "--seconds", "5"),
                      ("--allow-from", "192.0.2.0/24", "--closed", "--no-ssh", "--keep-open", "80")):
            self.assertEqual(self.system("firewall", "try", *extra, "--apply")[0], 1, extra)
        self.assertFalse((self.root / system_cm5.TRIAL).exists())

    def test_the_vpn_reaches_studio_only_and_forgets_a_removed_device(self):
        self.assertEqual(self.system("vpn", "add", "phone", "--out", str(self.work / "x"), "--apply")[0], 1)
        code, out = self.system("vpn", "on", "--endpoint", "radio.example", "--apply")
        self.assertEqual(code, 0, out)
        out_file = self.work / "phone.conf"
        code, out = self.system("vpn", "add", "phone", "--out", str(out_file), "--apply")
        self.assertEqual(code, 0, out)
        device = out_file.read_text(encoding="ascii")
        private = device.split("PrivateKey = ")[1].split("\n")[0]
        self.assertEqual(len(private), 44)
        self.assertNotIn(private, out)
        self.assertEqual(out_file.stat().st_mode & 0o777, 0o600)
        self.assertIn("Endpoint = radio.example:51820\n", device)
        interface = self.read(system_cm5.VPN_CONF)
        self.assertNotIn(private, interface)
        self.assertIn("# phone\n[Peer]", interface)
        rules = self.read(system_cm5.VPN_RULES)
        self.assertIn('iifname "wg-synwave" tcp dport 8471 accept', rules)
        self.assertIn('iifname "wg-synwave" drop', rules)
        state = json.loads(self.read(system_cm5.VPN_STATE))
        origin = f"https://{system_cm5.vpn_address(state, 1)}:8471"
        self.assertIn(origin, self.read("etc/synwave/synwave.env"))
        for place in (system_cm5.VPN_STATE, system_cm5.VPN_CONF):
            self.assertEqual((self.root / place).stat().st_mode & 0o777, 0o600, place)
        self.assertEqual(self.system("vpn", "add", "phone", "--out", str(self.work / "y"), "--apply")[0], 1)
        self.assertEqual(self.system("vpn", "remove", "phone", "--apply")[0], 0)
        self.assertNotIn("[Peer]", self.read(system_cm5.VPN_CONF))
        self.assertEqual(self.system("vpn", "off", "--apply")[0], 0)
        self.assertNotIn(origin, self.read("etc/synwave/synwave.env"))
        self.assertTrue((self.root / system_cm5.VPN_STATE).is_file())
        self.assertEqual(self.system("vpn", "on", "--apply")[0], 0)
        self.assertEqual(json.loads(self.read(system_cm5.VPN_STATE))["private"], state["private"])
        self.assertEqual(self.system("vpn", "off", "--forget", "--apply")[0], 0)
        self.assertFalse((self.root / system_cm5.VPN_STATE).exists())

    def test_time_sources_are_added_and_removed(self):
        self.assertIn("chrony is needed", self.system("time", "on", "--apply")[1])
        (self.root / "etc/chrony").mkdir(parents=True)
        self.assertEqual(self.system("time", "on", "--apply")[0], 0)
        self.assertIn("server time.cloudflare.com iburst nts\n", self.read(system_cm5.CHRONY))
        self.assertEqual(self.system("time", "off", "--apply")[0], 0)
        self.assertFalse((self.root / system_cm5.CHRONY).exists())
        self.assertEqual(self.system("time", "on", "--server", "bad name", "--apply")[0], 1)

    def test_uninstall_takes_the_settings_away(self):
        self.assertEqual(self.system("users", "on", "--apply")[0], 0)
        self.assertEqual(self.system("vpn", "on", "--endpoint", "radio.example", "--apply")[0], 0)
        self.assertEqual(self.system("firewall", "try", "--allow-from", "192.0.2.0/24", "--apply")[0], 0)
        self.assertEqual(self.system("firewall", "confirm", "--apply")[0], 0)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(manage_cm5.main(["uninstall", "--purge", "--apply", "--root", str(self.root)]), 0)
        said = out.getvalue()
        # A user with a running process cannot be removed: the services are stopped first.
        self.assertLess(said.index("disable --now synwave-server.service"), said.index("userdel synwave-server"))
        self.assertEqual([name for name in self.tree() if "synwave" in name.lower()], [])


@unittest.skipUnless(os.name == "posix" and shutil.which("node"), "needs node")
class ReadyTest(unittest.TestCase):
    def test_ready_is_said_when_the_server_answers_and_the_watchdog_is_fed(self):
        with tempfile.TemporaryDirectory() as folder, socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
            probe.close()
            log = Path(folder, "notify.log")
            stand_in = Path(folder, "systemd-notify")
            stand_in.write_text(f'#!/bin/sh\necho "$1" >> "{log}"\n', encoding="utf-8")
            stand_in.chmod(0o755)
            env = {**os.environ, "PATH": f"{folder}{os.pathsep}{os.environ['PATH']}", "NOTIFY_SOCKET": "/nowhere",
                   "WATCHDOG_USEC": "3000000", "SYNWAVE_READY": "server", "SYNWAVE_PORT": str(port)}
            program = ("setTimeout(() => require('node:http').createServer((q, r) => r.end('ok'))"
                       f".listen({port}, '127.0.0.1'), 700)")
            child = subprocess.Popen(["node", f"--import={ROOT / 'tools/synwave_ready.mjs'}", "-e", program], env=env)
            try:
                for _ in range(100):
                    if log.is_file() and "WATCHDOG=1" in log.read_text(encoding="utf-8"):
                        break
                    time.sleep(0.2)
                said = log.read_text(encoding="utf-8").split()
            finally:
                child.kill()
                child.wait()
        self.assertEqual(said[:2], ["--ready", "WATCHDOG=1"])


if __name__ == "__main__":
    unittest.main()
