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


def elf(machine: int) -> bytes:
    return b"\x7fELF\x02" + bytes(13) + machine.to_bytes(2, "little") + bytes(44)


@unittest.skipUnless(shutil.which("openssl"), "needs openssl")
class SignedDabPartsTest(unittest.TestCase):
    """The parts of the DAB+ chain come from signed packages; their source is only taken when asked."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name)
        self.published = self.work / "published"
        self.published.mkdir()
        self.key = self.work / "key.pem"
        self.openssl("genpkey", "-algorithm", "ed25519", "-out", str(self.key))
        public = self.openssl("pkey", "-in", str(self.key), "-pubout", "-outform", "DER")[-32:].hex()
        self.assets: dict[str, str] = {}
        self.ran: list[list[str]] = []
        self.source = mock.Mock(side_effect=AssertionError("the source was taken"))
        for patcher in (mock.patch.object(update_cm5, "PUBLIC_KEY", public),
                        mock.patch.object(update_cm5.platform, "machine", lambda: "aarch64"),
                        mock.patch.object(update_cm5, "latest", lambda repository: ("v1.2.3", self.assets)),
                        mock.patch.object(update_cm5, "download", lambda url, target: shutil.copyfile(url, target)),
                        mock.patch.object(update_cm5, "get_source", self.source),
                        mock.patch.object(update_cm5, "apt_get", lambda *_: True),
                        mock.patch.object(update_cm5, "own_folder", lambda *_: None),
                        mock.patch.object(update_cm5, "ENCODER_HOME", str(self.work / "encoder")),
                        mock.patch.object(update_cm5, "TOOLS_HOME", str(self.work / "tools-home")),
                        mock.patch.object(update_cm5, "TOOLS_COMMAND", str(self.work / "bin" / "synwave-tools"))):
            patcher.start()
            self.addCleanup(patcher.stop)

    def openssl(self, *arguments: str) -> bytes:
        return subprocess.run(["openssl", *arguments], check=True, capture_output=True).stdout

    def publish(self, part: str, files: dict[str, bytes], suffix: str = "", signed_as: str | None = None) -> Path:
        name = f"synwave-{part}-1.2.3{suffix}.tgz"
        archive = self.published / name
        with tarfile.open(archive, "w:gz") as tar:
            for member, data in files.items():
                info = tarfile.TarInfo(member)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        (self.work / "message").write_bytes(f"synwave-pkg/1|{signed_as or part}|1.2.3|{digest}".encode())
        signature = self.openssl("pkeyutl", "-sign", "-rawin", "-inkey", str(self.key), "-in", str(self.work / "message"))
        (self.published / (name + ".sha256")).write_text(f"{digest}  {name}\n", encoding="ascii")
        (self.published / (name + ".sig")).write_text(signature.hex() + "\n", encoding="ascii")
        self.assets.update({item.name: str(item) for item in self.published.iterdir()})
        return archive

    def encoder(self, machine: int = 0xB7, **options: str) -> None:
        self.publish("encoder", {name: elf(machine) for name in update_cm5.ENCODER_PROGRAMS}, **options)

    def quiet(self, step, *arguments):
        with contextlib.redirect_stdout(io.StringIO()):
            return step(self.work / "work", *arguments)

    def test_the_encoder_is_installed_from_its_signed_package_without_compiling(self) -> None:
        self.encoder()
        with mock.patch.object(update_cm5.subprocess, "run", side_effect=self.only_openssl):
            self.quiet(update_cm5.install_encoder, True)
        for name in update_cm5.ENCODER_PROGRAMS:
            self.assertEqual((self.work / "encoder" / name).read_bytes(), elf(0xB7))
        self.assertEqual((self.work / "encoder" / "VERSION").read_text(encoding="utf-8"), "1.2.3\n")

    real_run = staticmethod(subprocess.run)

    def only_openssl(self, command, **options):
        self.assertEqual(command[0], "openssl", "nothing but the signature check may run")
        return self.real_run(command, **options)

    def test_amd64_takes_the_package_of_its_processor(self) -> None:
        self.encoder(0xB7)
        self.encoder(0x3E, suffix="-amd64")
        with mock.patch.object(update_cm5.platform, "machine", lambda: "x86_64"):
            self.quiet(update_cm5.install_encoder, True)
        self.assertEqual((self.work / "encoder" / "synwave-aacenc").read_bytes(), elf(0x3E))

    def test_a_program_of_another_processor_is_not_installed(self) -> None:
        self.encoder(0x3E)
        with self.assertRaisesRegex(update_cm5.Stop, "not a program"):
            self.quiet(update_cm5.install_encoder, True)
        self.assertFalse((self.work / "encoder").exists())

    def test_a_package_signed_as_another_part_is_refused_also_with_unsigned_dab(self) -> None:
        self.encoder(signed_as="tools")
        for unsigned in (False, True):
            with self.assertRaisesRegex(update_cm5.Stop, "signature"):
                self.quiet(update_cm5.install_encoder, True, unsigned)
        self.assertFalse((self.work / "encoder").exists())

    def test_without_a_signed_package_nothing_of_the_source_is_touched(self) -> None:
        for step in (update_cm5.install_encoder, update_cm5.install_tools, update_cm5.install_stations):
            with self.subTest(step=step.__name__), self.assertRaisesRegex(update_cm5.Stop, "no signed package"):
                self.quiet(step, True)
        self.source.assert_not_called()

    def test_a_stations_package_without_its_installer_is_refused(self) -> None:
        self.publish("mux", {"synwave-muxd": elf(0xB7), "libsynwave-leveller.so": elf(0xB7), "synwave_stations.py": b""})
        with self.assertRaisesRegex(update_cm5.Stop, "no install_stations.sh"):
            self.quiet(update_cm5.install_stations, True)
        self.source.assert_not_called()

    def test_the_installer_of_the_verified_package_sets_up_the_stations(self) -> None:
        self.publish("mux", {"synwave-muxd": elf(0xB7), "libsynwave-leveller.so": elf(0xB7), "synwave_stations.py": b"",
                             "install_stations.sh": b"# installer"})

        def run(command, **options):
            if command[0] == "openssl":
                return self.real_run(command, **options)
            self.ran.append(command)
            return mock.Mock(returncode=0)

        with mock.patch.object(update_cm5.subprocess, "run", run), mock.patch.object(update_cm5, "STATIONS_UNIT", "/nowhere"), \
                mock.patch.object(update_cm5, "STATIONS_HOME", "/nowhere"), \
                mock.patch.object(update_cm5, "unit_state", lambda _: (True, True)):
            self.quiet(update_cm5.install_stations, True, False, False)
        files = self.work / "work" / "package-mux-1.2.3" / "files"
        self.assertEqual(self.ran, [["sh", str(files / "install_stations.sh"), "--programs", str(files), "--no-odr"]])

    def test_the_tools_and_their_native_receiver(self) -> None:
        self.publish("tools", {"synwave_tools/receiver.py": b"", "synwave-rx": elf(0xB7)})
        self.quiet(update_cm5.install_tools, True)
        self.assertTrue((self.work / "tools-home" / "synwave_tools" / "receiver.py").is_file())
        self.assertEqual((self.work / "tools-home" / "synwave-rx").read_bytes(), elf(0xB7))
        self.assertIn("SYNWAVE_RX", (self.work / "bin" / "synwave-tools").read_text(encoding="utf-8"))

    def test_the_unsigned_way_is_off_unless_asked(self) -> None:
        self.assertFalse(update_cm5.parser().parse_args([]).unsigned_dab)
        with mock.patch.object(update_cm5, "get_source", return_value=("1.2.3", self.work)) as source:
            self.quiet(update_cm5.install_encoder, False, True)
            source.assert_called_once()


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

        def fails(work: Path, apply: bool, **_) -> None:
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
                        mock.patch.object(update_cm5, "dab_package", lambda *_: ("1.2.3", Path(folder))), \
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
