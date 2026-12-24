# SYNWAVE - tests/test_update_cm5.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
"""The one command of install and update, without the network and without touching the machine."""
import contextlib
import io
import sys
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

    def test_the_key_is_the_one_of_the_releases(self) -> None:
        self.assertRegex(update_cm5.PUBLIC_KEY, r"^[0-9a-f]{64}$")

    def test_checks_of_a_machine_without_synwave_fail(self) -> None:
        with mock.patch.object(update_cm5, "INSTALLED", "/nowhere/installed.json"):
            self.assertEqual([good for good, _ in update_cm5.checks()], [False])


if __name__ == "__main__":
    unittest.main()
