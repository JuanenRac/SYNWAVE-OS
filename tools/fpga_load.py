#!/usr/bin/env python3
# =============================================================================
# SYNWAVE - tools/fpga_load.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""Loads a signed working image into the signal FPGA.

Without --apply it only checks the images and prints what it would do. The signature, the SHA-256 and the variant are
checked before a single byte is sent. The current image is tried twice and then the previous one once; when none is
accepted the FPGA stays with its rescue image and the program ends with an error.

Ways of loading (--method): "pcie" (partial reconfiguration through /dev/synwave0, the driver of tools/kernel) and "jtag"
(openFPGALoader over four GPIO lines, only when they are named with --jtag-pins). Tandem is not implemented. Neither way
has been tried on hardware: the PCIe one only against the emulated device.

An image is synwave-fpga-<variant>-<version>.bin with its .sha256 and .sig beside it; the signature is Ed25519 over
"synwave-pkg/1|fpga-<variant>|<version>|<sha256>", as for the other packages.
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from install_cm5 import signature_ok  # noqa: E402

try:
    import fcntl
except ImportError:  # pragma: no cover - only Linux talks to the device
    fcntl = None

VARIANTS = ("pro", "eco")
NAME = re.compile(r"synwave-fpga-(pro|eco)-(\d+\.\d+\.\d+)\.bin")
MAX_BYTES = 0x1000000
CHUNK = 4096
DONE = 3  # SWV_LOAD_DONE


class Refused(Exception):
    pass


class Image:
    def __init__(self, path: Path, variant: str, public_key: str):
        match = NAME.fullmatch(path.name)
        if not match:
            raise Refused(f"{path.name} is not named synwave-fpga-<variant>-<version>.bin")
        if match.group(1) != variant:
            raise Refused(f"{path.name} is for the {match.group(1)} variant, not for {variant}")
        self.name, self.version = path.name, match.group(2)
        try:
            self.data = path.read_bytes()
            stated = path.with_name(path.name + ".sha256").read_text(encoding="ascii", errors="replace").split()[:1]
            signature = path.with_name(path.name + ".sig").read_text(encoding="ascii", errors="replace").strip()
        except OSError as error:
            raise Refused(f"cannot read {path.name} with its .sha256 and .sig: {error}") from error
        if not self.data or len(self.data) % 4 or len(self.data) > MAX_BYTES:
            raise Refused(f"{path.name} is empty, too large or not a whole number of words")
        digest = hashlib.sha256(self.data).hexdigest()
        if stated != [digest]:
            raise Refused(f"{path.name} does not match its .sha256")
        message = f"synwave-pkg/1|fpga-{variant}|{self.version}|{digest}".encode()
        if not re.fullmatch(r"[0-9a-f]{128}", signature) or not signature_ok(public_key, message, bytes.fromhex(signature)):
            raise Refused(f"the signature of {path.name} is not right")


def crc32c(data: bytes) -> int:
    table = []
    for byte in range(256):
        value = byte
        for _ in range(8):
            value = (value >> 1) ^ (0x82F63B78 if value & 1 else 0)
        table.append(value)
    crc = 0xFFFFFFFF
    for byte in data:
        crc = table[(crc ^ byte) & 0xFF] ^ (crc >> 8)
    return crc ^ 0xFFFFFFFF


class LoadBegin(ctypes.Structure):
    _fields_ = [("length", ctypes.c_uint32), ("crc32c", ctypes.c_uint32)]


class LoadData(ctypes.Structure):
    _fields_ = [("data", ctypes.c_uint64), ("length", ctypes.c_uint32), ("reserved", ctypes.c_uint32)]


class LoadStatus(ctypes.Structure):
    _fields_ = [("state", ctypes.c_uint32), ("cause", ctypes.c_uint32), ("received", ctypes.c_uint32), ("build_id", ctypes.c_uint32)]


def ioc(direction: int, number: int, size: int) -> int:
    """The ioctl numbers of synwave_fpga_uapi.h, as Linux on arm64 and x86 makes them."""
    return direction << 30 | size << 16 | ord("S") << 8 | number


IOC_LOAD_BEGIN = ioc(1, 0x10, ctypes.sizeof(LoadBegin))
IOC_LOAD_DATA = ioc(1, 0x11, ctypes.sizeof(LoadData))
IOC_LOAD_END = ioc(2, 0x12, ctypes.sizeof(LoadStatus))
IOC_LOAD_ABORT = ioc(0, 0x13, 0)


class PciePartial:
    def __init__(self, device: str, ioctl=None):
        if ioctl is None:
            if fcntl is None:
                raise Refused("loading over PCIe needs Linux")
            ioctl = fcntl.ioctl
        self.device, self.ioctl = device, ioctl

    def load(self, image: Image) -> str:
        """An empty string when the image is running, else why it is not."""
        try:
            handle = os.open(self.device, os.O_RDWR)
        except OSError as error:
            return f"cannot open {self.device}: {error.strerror}"
        try:
            self.ioctl(handle, IOC_LOAD_BEGIN, LoadBegin(len(image.data), crc32c(image.data)))
            for at in range(0, len(image.data), CHUNK):
                part = ctypes.create_string_buffer(image.data[at:at + CHUNK], len(image.data[at:at + CHUNK]))
                self.ioctl(handle, IOC_LOAD_DATA, LoadData(ctypes.addressof(part), len(part), 0))
            status = LoadStatus()
            self.ioctl(handle, IOC_LOAD_END, status)
            if status.state != DONE:
                return f"the FPGA refused it (state {status.state}, cause {status.cause})"
            return ""
        except OSError as error:
            try:
                self.ioctl(handle, IOC_LOAD_ABORT)
            except OSError:
                pass
            return f"the driver refused it: {error.strerror}"
        finally:
            os.close(handle)


class Jtag:
    def __init__(self, pins: str, program: str, folder: Path):
        if not re.fullmatch(r"\d+:\d+:\d+:\d+", pins or ""):
            raise Refused("JTAG needs --jtag-pins TDI:TDO:TCK:TMS with the GPIO numbers of the board")
        self.pins, self.program, self.folder = pins, program, folder

    def load(self, image: Image) -> str:
        command = [self.program, "-c", "libgpiod", "--pins", self.pins, str(self.folder / image.name)]
        try:
            done = subprocess.run(command, capture_output=True, timeout=300)
        except (OSError, subprocess.TimeoutExpired) as error:
            return f"{self.program} did not run to the end: {error}"
        return "" if done.returncode == 0 else f"{self.program} ended with code {done.returncode}"


def load_with_fallback(loader, current: Image, previous: Image | None, say=print) -> bool:
    attempts = [current, current] + ([previous] if previous else [])
    for number, image in enumerate(attempts, 1):
        cause = loader.load(image)
        if not cause:
            say(f"FPGA_LOADED {image.name}")
            return True
        say(f"FPGA_LOAD_FAILED attempt {number} of {len(attempts)}, {image.name}: {cause}")
    say("CRITICAL no image was accepted: the FPGA stays with its rescue image, without emitting")
    return False


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--image", required=True, type=Path, help="the image to load")
    p.add_argument("--previous", type=Path, help="the image to fall back to")
    p.add_argument("--variant", required=True, choices=VARIANTS, help="the variant of the converter module")
    p.add_argument("--public-key", required=True, help="Ed25519 public key, 64 hex digits")
    p.add_argument("--method", default="pcie", choices=("pcie", "jtag"))
    p.add_argument("--device", default="/dev/synwave0")
    p.add_argument("--jtag-pins", help="TDI:TDO:TCK:TMS")
    p.add_argument("--jtag-program", default="openFPGALoader")
    p.add_argument("--apply", action="store_true", help="load; without it nothing is sent")
    o = p.parse_args(argv)
    try:
        if not re.fullmatch(r"[0-9a-f]{64}", o.public_key):
            raise Refused("--public-key must be 64 hexadecimal digits")
        current = Image(o.image, o.variant, o.public_key)
        previous = Image(o.previous, o.variant, o.public_key) if o.previous else None
        if previous and previous.name != current.name and o.method == "jtag" and o.previous.parent != o.image.parent:
            raise Refused("with JTAG both images are in the same folder")
        if not o.apply:
            print(f"plan: load {current.name} by {o.method}" + (f", falling back to {previous.name}" if previous else "")
                  + "; signatures checked, nothing sent")
            return 0
        loader = PciePartial(o.device) if o.method == "pcie" else Jtag(o.jtag_pins, o.jtag_program, o.image.parent)
        return 0 if load_with_fallback(loader, current, previous) else 1
    except Refused as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
