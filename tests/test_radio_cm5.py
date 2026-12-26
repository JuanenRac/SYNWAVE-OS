# SYNWAVE - tests/test_radio_cm5.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
"""BROADCAST and CONTROL from signed packages, into a staging tree with a key made for the test."""
import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import manage_cm5  # noqa: E402
import radio_cm5  # noqa: E402
import update_cm5  # noqa: E402

FILES = {"broadcast": ("synwave-fm", "synwave-broadcastd"), "control": ("synwave-supervisor-sim", "limits.example.cfg")}
UNITS = ("synwave-fm.service", "synwave-broadcastd.service", "synwave-supervisor.service")


@unittest.skipUnless(os.name == "posix" and shutil.which("openssl"), "the installer is for Linux and needs openssl")
class RadioTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name)
        self.root = self.work / "root"
        self.packages = self.work / "packages"
        self.packages.mkdir()
        server = self.root / "etc/systemd/system/synwave-server.service"
        server.parent.mkdir(parents=True)
        server.write_text("Description=SYNWAVE server\n", encoding="utf-8")
        self.key = self.work / "test-key.pem"
        subprocess.run(["openssl", "genpkey", "-algorithm", "ed25519", "-out", str(self.key)], check=True, capture_output=True)
        der = subprocess.run(["openssl", "pkey", "-in", str(self.key), "-pubout", "-outform", "DER"], check=True,
                             capture_output=True).stdout
        self.public = der[-32:].hex()

    def package(self, part: str, version: str, leave_out: str = "", sign_as: str = "") -> Path:
        files = {name: f"{name} {version}".encode() for name in FILES[part] if name != leave_out}
        files["VERSION"] = f"{version}\n".encode()
        path = self.packages / f"synwave-{part}-{version}.tgz"
        with tarfile.open(path, "w:gz") as tar:
            for name, data in files.items():
                info = tarfile.TarInfo(name)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        message = self.work / "message"
        message.write_bytes(f"synwave-pkg/1|{sign_as or part}|{version}|{digest}".encode())
        signature = subprocess.run(["openssl", "pkeyutl", "-sign", "-rawin", "-inkey", str(self.key), "-in", str(message)],
                                   check=True, capture_output=True).stdout
        path.with_name(path.name + ".sha256").write_text(f"{digest}  {path.name}\n", encoding="ascii")
        path.with_name(path.name + ".sig").write_text(signature.hex() + "\n", encoding="ascii")
        return path

    def both(self, version: str) -> None:
        self.package("broadcast", version)
        self.package("control", version)

    def radio(self, *arguments: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = radio_cm5.main([*arguments, "--root", str(self.root)])
        return code, out.getvalue()

    def install(self, *extra: str) -> tuple[int, str]:
        return self.radio("install", "--packages", str(self.packages), "--public-key", self.public, *extra)

    def manage(self, *arguments: str) -> None:
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(manage_cm5.main([*arguments, "--apply", "--root", str(self.root)]), 0)

    def text(self, place: str) -> str:
        return (self.root / place).read_text(encoding="utf-8")

    def tree(self) -> dict[str, bytes]:
        return {path.relative_to(self.root).as_posix(): path.read_bytes() for path in self.root.rglob("*") if path.is_file()}

    def test_the_plan_changes_nothing(self):
        self.both("1.0.0")
        before = self.tree()
        code, out = self.install()
        self.assertEqual(code, 0, out)
        for unit in UNITS:
            self.assertIn(f"enable and start {unit}", out)
        self.assertIn("nothing was changed", out)
        self.assertNotIn("systemctl", out)
        self.assertEqual(self.tree(), before)

    def test_the_first_time_the_services_are_enabled_and_started_without_outputs_or_arming(self):
        self.both("1.0.0")
        code, out = self.install("--apply")
        self.assertEqual(code, 0, out)
        for unit in UNITS:
            self.assertIn(f"systemctl enable {unit}", out)
            self.assertIn(f"systemctl restart {unit}", out)
        self.assertEqual(self.text("opt/synwave/broadcast/synwave-broadcastd"), "synwave-broadcastd 1.0.0")
        self.assertEqual(self.text("opt/synwave/control/synwave-supervisor-sim"), "synwave-supervisor-sim 1.0.0")
        self.assertNotIn("output", self.text("etc/synwave/broadcastd.conf"))
        for line in ("mpx_measure = off", "uecp = off", "ews = off"):
            self.assertIn(line + "\n", self.text("etc/synwave/fm.conf"))
        unit = self.text("etc/systemd/system/synwave-supervisor.service")
        self.assertIn("/etc/synwave/supervisor/limits.example.cfg", unit)
        self.assertNotIn("--socket-arm", unit)
        self.assertFalse((self.root / "etc/synwave/supervisor/limits.cfg").exists())
        record = json.loads(self.text("var/lib/synwave-update/radio.json"))
        self.assertEqual({part: entry["version"] for part, entry in record.items()}, {"broadcast": "1.0.0", "control": "1.0.0"})

    def test_what_was_switched_off_stays_off_and_an_older_release_is_refused(self):
        self.both("1.0.0")
        self.assertEqual(self.install("--apply")[0], 0)
        self.manage("broadcastd", "off")
        self.manage("supervisor", "off")
        self.both("1.1.0")
        code, out = self.install("--apply")
        self.assertEqual(code, 0, out)
        self.assertIn("systemctl restart synwave-fm.service", out)
        for unit in ("synwave-broadcastd.service", "synwave-supervisor.service"):
            self.assertIn(f"{unit} stays switched off", out)
            self.assertNotIn(f"systemctl restart {unit}", out)
        self.assertEqual(self.text("opt/synwave/broadcast/synwave-broadcastd"), "synwave-broadcastd 1.1.0")
        for path in self.packages.glob("*1.1.0*"):
            path.unlink()
        code, out = self.install("--apply")
        self.assertEqual(code, 1, out)
        self.assertIn("is older", out)

    def test_the_way_back_and_forth(self):
        self.both("1.0.0")
        self.assertEqual(self.install("--apply")[0], 0)
        self.assertEqual(self.radio("rollback", "--apply")[0], 3)
        for version in ("1.1.0", "1.2.0"):
            self.both(version)
            self.assertEqual(self.install("--apply")[0], 0)
        self.assertFalse((self.root / "opt/synwave/releases/broadcast-1.0.0").exists())
        code, out = self.radio("rollback")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.text("opt/synwave/broadcast/synwave-fm"), "synwave-fm 1.2.0")
        code, out = self.radio("rollback", "--apply")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.text("opt/synwave/broadcast/synwave-fm"), "synwave-fm 1.1.0")
        self.assertEqual(self.text("opt/synwave/control/synwave-supervisor-sim"), "synwave-supervisor-sim 1.1.0")

    def test_a_part_that_does_not_stay_up_is_taken_back_and_leaves_the_other(self):
        def fails(installer, unit, proof):
            if unit == "synwave-broadcastd.service":
                raise radio_cm5.Refused(f"{unit} does not run")

        self.both("1.0.0")
        with mock.patch.object(radio_cm5, "healthy", fails):
            code, out = self.install("--apply")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL broadcast", out)
        for place in ("etc/systemd/system/synwave-fm.service", "etc/systemd/system/synwave-broadcastd.service",
                      "etc/synwave/fm.conf", "etc/synwave/broadcastd.conf", "opt/synwave/broadcast/synwave-fm",
                      "opt/synwave/releases/broadcast-1.0.0/synwave-fm"):
            self.assertFalse((self.root / place).exists(), place)
        self.assertTrue((self.root / "etc/systemd/system/synwave-supervisor.service").is_file())
        self.assertEqual(list(json.loads(self.text("var/lib/synwave-update/radio.json"))), ["control"])

    def test_a_failed_update_keeps_the_version_that_ran(self):
        self.both("1.0.0")
        self.assertEqual(self.install("--apply")[0], 0)
        before = self.tree()
        self.both("1.1.0")
        with mock.patch.object(radio_cm5, "healthy", side_effect=radio_cm5.Refused("no")):
            self.assertEqual(self.install("--apply")[0], 1)
        self.assertEqual(self.tree(), before)

    def test_a_wrong_signature_or_a_missing_program_installs_nothing_of_that_part(self):
        self.package("broadcast", "1.0.0", sign_as="control")
        self.package("control", "1.0.0", leave_out="synwave-supervisor-sim")
        before = self.tree()
        code, out = self.install("--apply")
        self.assertEqual(code, 1, out)
        self.assertIn("signature of synwave-broadcast-1.0.0.tgz is not right", out)
        self.assertIn("lacks synwave-supervisor-sim", out)
        self.assertEqual(self.tree(), before)

    def test_it_needs_synwave_installed(self):
        (self.root / "etc/systemd/system/synwave-server.service").unlink()
        self.both("1.0.0")
        code, out = self.install("--apply")
        self.assertEqual(code, 1, out)
        self.assertIn("not installed", out)

    def test_uninstall_removes_the_services(self):
        (self.root / "opt/synwave").mkdir(parents=True)
        (self.root / "opt/synwave/.synwave-install").write_text("SYNWAVE\n", encoding="utf-8")  # as install_cm5.py leaves it
        self.both("1.0.0")
        self.assertEqual(self.install("--apply")[0], 0)
        self.manage("uninstall")
        for unit in UNITS:
            self.assertFalse((self.root / "etc/systemd/system" / unit).exists(), unit)


class DownloadTest(unittest.TestCase):
    """What update_cm5.py takes from the releases, on any system."""

    def fetch(self, releases: dict[str, dict[str, str]], parts=("broadcast", "control")):
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(update_cm5, "latest", lambda repository: ("v1.2.3", releases[repository])), \
                mock.patch.object(update_cm5, "download", lambda url, target: target.write_bytes(url.encode())), \
                contextlib.redirect_stdout(out):
            found, left, failed = update_cm5.get_radio(Path(folder), list(parts))
            names = sorted(path.name for path in found.iterdir())
        return names, left, failed, out.getvalue()

    def test_only_a_signed_package_is_taken(self):
        name = "synwave-broadcast-1.2.3.tgz"
        signed = {item: item for item in (name, name + ".sha256", name + ".sig")}
        names, left, failed, text = self.fetch({"SYNWAVE-BROADCAST": signed, "SYNWAVE-CONTROL": {}})
        self.assertEqual(names, sorted(signed))
        self.assertEqual((left, failed), (["control"], []))
        self.assertIn("control is left out, its services stay off", text)

    def test_nothing_runs_with_an_installer_that_cannot_or_with_both_left_out(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(update_cm5.subprocess, "run") as run, \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(update_cm5.install_radio(Path(folder), Path(folder), True, ["broadcast"]), (["broadcast"], []))
            self.assertEqual(update_cm5.install_radio(Path(folder), Path(folder), True, []), ([], []))
            (Path(folder) / "radio_cm5.py").write_text("", encoding="utf-8")
            with mock.patch.object(update_cm5, "get_radio", lambda work, parts: (Path(folder), parts, [])):
                update_cm5.install_radio(Path(folder), Path(folder), True, ["broadcast", "control"])
            run.assert_not_called()

    def test_the_plan_is_passed_on_without_apply(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "radio_cm5.py").write_text("", encoding="utf-8")
            for apply in (False, True):
                with mock.patch.object(update_cm5, "get_radio", lambda work, parts: (Path(folder), [], [])), \
                        mock.patch.object(update_cm5.subprocess, "run", return_value=mock.Mock(returncode=0)) as run:
                    self.assertEqual(update_cm5.install_radio(Path(folder), Path(folder), apply, ["control"]), ([], []))
                self.assertEqual("--apply" in run.call_args.args[0], apply)

    def test_only_arm64_programs_count(self):
        head = b"\x7fELF\x02\x01\x01" + bytes(11)
        self.assertTrue(radio_cm5.arm64(head + b"\xb7\x00"))
        self.assertFalse(radio_cm5.arm64(head + b"\x3e\x00"))
        self.assertFalse(radio_cm5.arm64(b"#!/bin/sh\n"))


if __name__ == "__main__":
    unittest.main()
