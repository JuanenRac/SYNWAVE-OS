#!/usr/bin/env bash
# SYNWAVE - tests/fpga_emulator/model_test.sh
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
#
# Host test of the simulated device with the address and undefined behaviour sanitizers.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
out="${1:?usage: model_test.sh OUTPUT_FOLDER}"
mkdir -p "$out"
gcc -std=gnu11 -O1 -g -Wall -Wextra -Wno-unused-parameter -Werror -fsanitize=address,undefined -fno-sanitize-recover=all \
    -I "$here" -I "$here/../../tools/kernel" "$here/synwave_model.c" "$here/model_test.c" -o "$out/model_test"
"$out/model_test"
