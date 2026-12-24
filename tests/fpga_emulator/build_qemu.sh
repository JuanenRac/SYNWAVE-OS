#!/usr/bin/env bash
# SYNWAVE - tests/fpga_emulator/build_qemu.sh
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
#
# Builds a QEMU, at a fixed commit, that has the simulated device (-device synwave-fpga), into PREFIX.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source_dir="${1:?usage: build_qemu.sh SOURCE_FOLDER PREFIX}"
prefix="${2:?usage: build_qemu.sh SOURCE_FOLDER PREFIX}"
tag=v10.0.9
commit=59fa90c0152bfa80c7b9c75d835bcaec380ed6b7

git clone --quiet --depth 1 --branch "$tag" https://gitlab.com/qemu-project/qemu.git "$source_dir"
test "$(git -C "$source_dir" rev-parse HEAD)" = "$commit"
cp "$here/synwave_qemu.c" "$here/synwave_model.c" "$here/synwave_model.h" \
    "$here/../../tools/kernel/synwave_fpga_map.h" "$here/../../tools/kernel/synwave_fpga_map_example.h" "$source_dir/hw/misc/"
echo "system_ss.add(files('synwave_qemu.c', 'synwave_model.c'))" >> "$source_dir/hw/misc/meson.build"
sed -i '1i #define SWM_IN_QEMU 1' "$source_dir/hw/misc/synwave_model.c"
mkdir -p "$source_dir/build"
cd "$source_dir/build"
../configure --prefix="$prefix" --target-list=x86_64-softmmu --without-default-features --enable-kvm --enable-tcg \
    --disable-docs --disable-tools
ninja
ninja install
