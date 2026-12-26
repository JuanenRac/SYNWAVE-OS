# SYNWAVE - tests/test_update_cm5.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
"""The one command of install and update, without the network and without touching the machine."""
import contextlib
import hashlib
import io
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import update_cm5  # noqa: E402


def release(repository: str) -> tuple[str, dict[str, str]]:
    component = repository.split("-")[1].lower()
    name = "synwave_analyzer-1.2.3-py3-none-any.whl" if component == "rf" else f"synwave-{component}-1.2.3.tgz"
    return "v1.2.3", {wanted: "address/" + wanted for wanted in (name, name + ".sha256", name + ".sig")}


@unittest.skipUnless(shutil.which("openssl"), "needs openssl")
class InstallerOfTheReleaseTest(unittest.TestCase):
    """What is run as root comes from the signed package of SYNWAVE-OS, never from anything unverified."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name)
        self.published = self.work / "published"
        self.published.mkdir()
        key = self.work / "key.pem"
        self.openssl("genpkey", "-algorithm", "ed25519", "-out", str(key))
        public = self.openssl("pkey", "-in", str(key), "-pubout", "-outform", "DER")[-32:].hex()
        self.archive = self.published / "synwave-os-1.2.3.tgz"
        with tarfile.open(self.archive, "w:gz") as tar:
            info = tarfile.TarInfo("tools/install_cm5.py")
            info.size = len(b"# installer")
            tar.addfile(info, io.BytesIO(b"# installer"))
        digest = hashlib.sha256(self.archive.read_bytes()).hexdigest()
        (self.work / "message").write_bytes(f"synwave-pkg/1|os|1.2.3|{digest}".encode())
        signature = self.openssl("pkeyutl", "-sign", "-rawin", "-inkey", str(key), "-in", str(self.work / "message"))
        (self.published / "synwave-os-1.2.3.tgz.sha256").write_text(f"{digest}\n", encoding="ascii")
        (self.published / "synwave-os-1.2.3.tgz.sig").write_text(signature.hex() + "\n", encoding="ascii")
        self.assets = {path.name: str(path) for path in self.published.iterdir()}
        for patcher in (mock.patch.object(update_cm5, "PUBLIC_KEY", public),
                        mock.patch.object(update_cm5, "latest", lambda repository: ("v1.2.3", self.assets)),
                        mock.patch.object(update_cm5, "download", lambda url, target: shutil.copyfile(url, target))):
            patcher.start()
            self.addCleanup(patcher.stop)

    def openssl(self, *arguments: str) -> bytes:
        return subprocess.run(["openssl", *arguments], check=True, capture_output=True).stdout

    def installer(self, unsigned: bool = False) -> Path:
        with contextlib.redirect_stdout(io.StringIO()):
            return update_cm5.get_installer(self.work / "work", unsigned)

    def test_the_signed_package_is_unpacked_afresh(self) -> None:
        tools = self.installer()
        (tools / "install_cm5.py").write_text("changed on disk", encoding="utf-8")
        self.assertEqual((self.installer() / "install_cm5.py").read_bytes(), b"# installer")

    def test_a_package_that_was_changed_is_refused_also_when_unsigned_ones_are_taken(self) -> None:
        self.archive.write_bytes(self.archive.read_bytes() + b"x")
        (self.published / "synwave-os-1.2.3.tgz.sha256").write_text(hashlib.sha256(self.archive.read_bytes()).hexdigest(),
                                                                    encoding="ascii")
        for unsigned in (False, True):
            with self.assertRaisesRegex(update_cm5.Stop, "signature"):
                self.installer(unsigned)
        self.assertFalse(list((self.work / "work").rglob("install_cm5.py")))

    def test_a_release_without_a_signed_package_runs_nothing_unless_asked(self) -> None:
        del self.assets["synwave-os-1.2.3.tgz.sig"]
        with mock.patch.object(update_cm5, "get_source", return_value=("1.2.3", self.work)) as source:
            with self.assertRaisesRegex(update_cm5.Stop, "no signed package"):
                self.installer()
            source.assert_not_called()
            self.assertEqual(self.installer(True), self.work / "tools")


class UpdateTest(unittest.TestCase):
    def test_packages_of_the_latest_releases_in_their_own_folder(self) -> None:
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(update_cm5, "latest", release), \
                mock.patch.object(update_cm5, "fetch", lambda url: url.encode()), contextlib.redirect_stdout(io.StringIO()):
            found = update_cm5.get_packages(Path(folder))
            self.assertEqual(found.name, "packages-1.2.3-1.2.3")
            self.assertEqual(len(list(found.iterdir())), 9)

    def test_an_analyzer_release_without_signature_is_left_out(self) -> None:
        def unsigned(repository: str) -> tuple[str, dict[str, str]]:
            return ("v1.2.3", {}) if repository.endswith("ANALYZER") else release(repository)

        out = io.StringIO()
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(update_cm5, "latest", unsigned), \
                mock.patch.object(update_cm5, "fetch", lambda url: url.encode()), contextlib.redirect_stdout(out):
            self.assertEqual(len(list(update_cm5.get_packages(Path(folder)).iterdir())), 6)
        self.assertIn("left out", out.getvalue())

    def test_a_release_without_signature_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(update_cm5, "latest", lambda repository: ("v1.2.3", {})):
            with self.assertRaises(update_cm5.Stop):
                update_cm5.get_packages(Path(folder))

    def test_apply_needs_root_and_touches_nothing(self) -> None:
        with mock.patch.object(update_cm5.os, "geteuid", lambda: 1000, create=True), \
                mock.patch.object(update_cm5, "get_installer") as installer, contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(update_cm5.main(["--apply"]), 1)
            installer.assert_not_called()

    def aac(self, apply: bool, present: bool, results: list[bool]) -> tuple[list[tuple[str, ...]], str]:
        calls: list[tuple[str, ...]] = []

        def apt(*arguments: str) -> bool:
            calls.append(arguments)
            return results.pop(0)

        out = io.StringIO()
        with mock.patch.object(update_cm5, "aac_library", lambda: present), mock.patch.object(update_cm5, "apt_get", apt), \
                contextlib.redirect_stdout(out):
            update_cm5.install_aac(apply)
        return calls, out.getvalue()

    def test_libfaad2_is_installed_only_when_missing_and_applying(self) -> None:
        self.assertEqual(self.aac(True, True, [])[0], [])
        self.assertEqual(self.aac(False, False, [])[0], [])
        calls, text = self.aac(True, False, [True])
        self.assertEqual([call[0] for call in calls], ["install"])
        self.assertIn("libfaad2", calls[0])
        self.assertIn("installed", text)

    def test_libfaad2_that_is_not_available_does_not_stop_the_rest(self) -> None:
        calls, text = self.aac(True, False, [False, True, False])
        self.assertEqual([call[0] for call in calls], ["install", "update", "install"])
        self.assertIn("could not be installed", text)
        self.assertIn("could not be installed", self.aac(True, False, [False, False])[1])

    def test_without_apt_nothing_runs(self) -> None:
        with mock.patch.object(update_cm5.shutil, "which", lambda name: None), mock.patch.object(update_cm5.subprocess, "run") as run:
            self.assertFalse(update_cm5.apt_get("install", "libfaad2"))
            run.assert_not_called()

    def test_a_release_without_the_wanted_file_is_said(self) -> None:
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(update_cm5, "latest", release), \
                mock.patch.object(update_cm5, "download", lambda url, target: target.write_bytes(b"")), \
                mock.patch.object(update_cm5.tarfile, "open"):
            with self.assertRaisesRegex(update_cm5.Stop, "has no tools/install_stations.sh yet"):
                update_cm5.get_source("SYNWAVE-MUX", Path(folder), "tools/install_stations.sh")

    def test_a_part_of_the_dab_chain_that_fails_leaves_the_others(self) -> None:
        done: list[str] = []

        def fails(work: Path, apply: bool) -> None:
            raise update_cm5.Stop("no")

        with mock.patch.object(update_cm5, "install_stations", fails), \
                mock.patch.object(update_cm5, "install_encoder", lambda work, apply: done.append("encoder")), \
                mock.patch.object(update_cm5, "install_tools", lambda work, apply: done.append("tools")), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(update_cm5.install_dab(Path("."), False), ["stations service"])
        self.assertEqual(done, ["encoder", "tools"])

    def test_the_stations_service_stays_as_it_was_unless_asked_to_start(self) -> None:
        for before, start, expected in (((False, False), False, ["stop", "disable"]), ((True, False), False, ["stop"]),
                                        ((True, True), False, []), ((False, False), True, [])):
            with self.subTest(before=before, start=start), tempfile.TemporaryDirectory() as folder:
                unit = Path(folder) / "synwave-stations.service"
                unit.write_text("", encoding="utf-8")
                ran: list[list[str]] = []

                def run(command, **_):
                    ran.append(command)
                    return mock.Mock(returncode=0)

                with mock.patch.object(update_cm5, "STATIONS_UNIT", str(unit)), mock.patch.object(update_cm5, "STATIONS_HOME", folder), \
                        mock.patch.object(update_cm5, "get_source", lambda *_: ("1.2.3", Path(folder))), \
                        mock.patch.object(update_cm5, "unit_state", lambda _: before), mock.patch.object(update_cm5.subprocess, "run", run):
                    update_cm5.install_stations(Path(folder), True, start)
                self.assertEqual([command[1] for command in ran if command[0] == "systemctl"], expected)

    def test_the_stations_installer_gets_our_encoder_and_no_odr_only_when_it_can(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            script = Path(folder) / "install_stations.sh"
            source = mock.patch.object(update_cm5, "get_source", lambda *_: ("1.2.3", Path("encoder-source")))
            script.write_text("old installer", encoding="utf-8")
            with source:
                self.assertEqual(update_cm5.stations_options(script, Path(folder), True), [])
                with self.assertRaisesRegex(update_cm5.Stop, "no --no-odr"):
                    update_cm5.stations_options(script, Path(folder), False)
                script.write_text("[--encoder FOLDER] [--no-odr]", encoding="utf-8")
                self.assertEqual(update_cm5.stations_options(script, Path(folder), False),
                                 ["--encoder", "encoder-source", "--no-odr"])

    def test_the_key_is_the_one_of_the_releases(self) -> None:
        self.assertRegex(update_cm5.PUBLIC_KEY, r"^[0-9a-f]{64}$")

    def test_checks_of_a_machine_without_synwave_fail(self) -> None:
        with mock.patch.object(update_cm5, "INSTALLED", "/nowhere/installed.json"):
            self.assertEqual([good for good, _ in update_cm5.checks()], [False])


if __name__ == "__main__":
    unittest.main()
