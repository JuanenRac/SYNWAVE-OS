# =============================================================================
# SYNWAVE - tests/test_fpga_load.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""Loading of the FPGA image: what is checked before sending, the order of the attempts and the calls made. No device."""
from __future__ import annotations

import contextlib
import hashlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import fpga_load  # noqa: E402

KEY = "00" * 32


def write_image(folder: Path, name: str, data: bytes, digest: str | None = None) -> Path:
    path = folder / name
    path.write_bytes(data)
    (folder / (name + ".sha256")).write_text(f"{digest or hashlib.sha256(data).hexdigest()}  {name}\n", encoding="ascii")
    (folder / (name + ".sig")).write_text("ab" * 64 + "\n", encoding="ascii")
    return path


class Loader:
    def __init__(self, *answers: str):
        self.answers, self.asked = list(answers), []

    def load(self, image) -> str:
        self.asked.append(image.name)
        return self.answers.pop(0)


class ImageTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        patch = mock.patch.object(fpga_load, "signature_ok", return_value=True)
        self.signature = patch.start()
        self.addCleanup(patch.stop)

    def refused(self, path: Path, variant: str = "pro") -> str:
        with self.assertRaises(fpga_load.Refused) as caught:
            fpga_load.Image(path, variant, KEY)
        return str(caught.exception)

    def test_signed_message_names_variant_version_and_digest(self):
        path = write_image(self.folder, "synwave-fpga-pro-1.2.3.bin", b"abcd")
        fpga_load.Image(path, "pro", KEY)
        message = self.signature.call_args.args[1]
        self.assertEqual(message, f"synwave-pkg/1|fpga-pro|1.2.3|{hashlib.sha256(b'abcd').hexdigest()}".encode())

    def test_what_is_refused_before_sending(self):
        self.assertIn("not for eco", self.refused(write_image(self.folder, "synwave-fpga-pro-1.0.0.bin", b"abcd"), "eco"))
        self.assertIn("named", self.refused(write_image(self.folder, "image.bin", b"abcd")))
        self.assertIn(".sha256", self.refused(write_image(self.folder, "synwave-fpga-pro-1.0.1.bin", b"abcd", "0" * 64)))
        self.assertIn("words", self.refused(write_image(self.folder, "synwave-fpga-pro-1.0.2.bin", b"abc")))
        self.signature.return_value = False
        self.assertIn("signature", self.refused(write_image(self.folder, "synwave-fpga-pro-1.0.3.bin", b"abcd")))

    def test_current_twice_then_previous_once_then_rescue(self):
        current = fpga_load.Image(write_image(self.folder, "synwave-fpga-pro-2.0.0.bin", b"abcd"), "pro", KEY)
        previous = fpga_load.Image(write_image(self.folder, "synwave-fpga-pro-1.0.0.bin", b"efgh"), "pro", KEY)
        said: list[str] = []
        loader = Loader("no", "no", "no")
        self.assertFalse(fpga_load.load_with_fallback(loader, current, previous, said.append))
        self.assertEqual(loader.asked, [current.name, current.name, previous.name])
        self.assertIn("CRITICAL", said[-1])
        loader = Loader("no", "")
        self.assertTrue(fpga_load.load_with_fallback(loader, current, previous, said.append))
        self.assertEqual(loader.asked, [current.name, current.name])

    def test_without_apply_nothing_is_sent(self):
        path = write_image(self.folder, "synwave-fpga-eco-1.0.0.bin", b"abcd")
        with mock.patch.object(fpga_load, "PciePartial", side_effect=AssertionError), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(fpga_load.main(["--image", str(path), "--variant", "eco", "--public-key", KEY]), 0)

    def test_pcie_calls_in_order_and_abort_on_error(self):
        image = fpga_load.Image(write_image(self.folder, "synwave-fpga-pro-1.0.0.bin", bytes(10000)), "pro", KEY)
        device = self.folder / "device"
        device.write_bytes(b"")
        calls: list[int] = []

        def good(_handle, number, argument=None):
            calls.append(number)
            if number == fpga_load.IOC_LOAD_END:
                argument.state = 3

        self.assertEqual(fpga_load.PciePartial(str(device), good).load(image), "")
        self.assertEqual(calls, [fpga_load.IOC_LOAD_BEGIN] + [fpga_load.IOC_LOAD_DATA] * 3 + [fpga_load.IOC_LOAD_END])
        calls.clear()

        def broken(_handle, number, argument=None):
            calls.append(number)
            if number == fpga_load.IOC_LOAD_DATA:
                raise OSError(5, "Input/output error")

        self.assertIn("driver refused", fpga_load.PciePartial(str(device), broken).load(image))
        self.assertEqual(calls[-1], fpga_load.IOC_LOAD_ABORT)

    def test_jtag_only_with_named_lines(self):
        with self.assertRaises(fpga_load.Refused):
            fpga_load.Jtag(None, "openFPGALoader", self.folder)
        image = fpga_load.Image(write_image(self.folder, "synwave-fpga-pro-1.0.0.bin", b"abcd"), "pro", KEY)
        with mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run:
            self.assertEqual(fpga_load.Jtag("1:2:3:4", "openFPGALoader", self.folder).load(image), "")
        self.assertEqual(run.call_args.args[0], ["openFPGALoader", "-c", "libgpiod", "--pins", "1:2:3:4",
                                                 str(self.folder / image.name)])

    def test_check_value_of_crc32c(self):
        self.assertEqual(fpga_load.crc32c(b"123456789"), 0xE3069283)


@unittest.skipUnless(sys.platform == "linux" and shutil.which("gcc"), "needs Linux and gcc")
class NumbersTest(unittest.TestCase):
    def test_ioctl_numbers_are_those_of_the_header(self):
        names = ("BEGIN", "DATA", "END", "ABORT")
        source = '#include <stdio.h>\n#include "synwave_fpga_uapi.h"\nint main(void){' + "".join(
            f'printf("%lu\\n",(unsigned long)SWV_IOC_LOAD_{name});' for name in names) + "return 0;}\n"
        with tempfile.TemporaryDirectory() as folder:
            program = os.path.join(folder, "numbers")
            Path(program + ".c").write_text(source, encoding="ascii")
            subprocess.run(["gcc", "-I", str(ROOT / "tools" / "kernel"), program + ".c", "-o", program], check=True)
            printed = subprocess.run([program], check=True, capture_output=True, text=True).stdout.split()
        self.assertEqual([int(n) for n in printed], [getattr(fpga_load, f"IOC_LOAD_{name}") for name in names])


if __name__ == "__main__":
    unittest.main()
