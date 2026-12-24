#!/usr/bin/env bash
# SYNWAVE - tests/fpga_emulator/run_guest.sh
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
#
# Builds the driver for a kernel, puts it with the test program in an initramfs and boots that kernel with the simulated
# device. Needs gcc, cpio, the headers of the kernel and a QEMU from build_qemu.sh.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
qemu="${1:?usage: run_guest.sh QEMU KERNEL_IMAGE KERNEL_HEADERS OUTPUT_FOLDER}"
kernel="${2:?}"
headers="${3:?}"
out="${4:?}"

mkdir -p "$out/module" "$out/root/proc" "$out/root/sys" "$out/root/dev"
cp "$here"/../../tools/kernel/{Makefile,synwave_fpga.c,synwave_fpga_map.h,synwave_fpga_map_example.h,synwave_fpga_uapi.h} \
    "$out/module/"
make -C "$out/module" KDIR="$headers" KCFLAGS=-Werror
gcc -std=gnu11 -O2 -static -Wall -Wextra -Wno-unused-parameter -Werror -I "$here" -I "$here/../../tools/kernel" \
    "$here/guest_test.c" "$here/synwave_model.c" -o "$out/root/init"
cp "$out/module/synwave_fpga.ko" "$out/root/"
(cd "$out/root" && find . | cpio --quiet -o -H newc | gzip -1) > "$out/initrd.gz"

accel=tcg
if [ -w /dev/kvm ]; then accel=kvm; fi
echo "accelerator: $accel"
timeout 900 "$qemu" -M q35 -accel "$accel" -m 1024 -smp 2 -nodefaults -nographic -no-reboot -serial stdio \
    -kernel "$kernel" -initrd "$out/initrd.gz" -append "console=ttyS0 panic=-1 loglevel=5 log_buf_len=4M" \
    -device synwave-fpga | tee "$out/console.log"
grep -q '^SWV_TEST=PASS' "$out/console.log"
