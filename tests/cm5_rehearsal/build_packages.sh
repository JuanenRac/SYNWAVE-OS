#!/usr/bin/env bash
# SYNWAVE - tests/cm5_rehearsal/build_packages.sh
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# Builds the four programs from the checkouts under $1 and packs them into $2, with the content and names of a release.
set -euo pipefail
sources="$1"
out="$(mkdir -p "$2" && cd "$2" && pwd)"
mkdir -p "$out/synwave" "$out/nexuswave"
version() { python3 -c 'import json, sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["version"])' "$1"; }
# "synwave" as a third argument leaves NEXUSWAVE out.
only="${3:-}"
for name in SYNWAVE-SERVER SYNWAVE-STUDIO ${only:-NEXUSWAVE-SERVER NEXUSWAVE-STUDIO}; do
  [ "$name" = synwave ] && continue
  (cd "$sources/$name" && npm ci --ignore-scripts --no-audit --no-fund && npm run build)
done
cd "$sources/SYNWAVE-SERVER"
tar -czf "$out/synwave/synwave-server-$(version synwave.project.json).tgz" dist package.json package-lock.json LICENSE
cd "$sources/SYNWAVE-STUDIO"
tar -czf "$out/synwave/synwave-studio-$(version synwave.project.json).tgz" dist LICENSE
# The wheel of the analyzer where its sources were fetched (the rehearsal of the compute module).
[ ! -d "$sources/SYNWAVE-RF-ANALYZER" ] || python3 -m pip wheel --quiet --no-deps --wheel-dir "$out/synwave" "$sources/SYNWAVE-RF-ANALYZER"
# BROADCAST and CONTROL, built for this processor, with the content of their package builds.
if [ -d "$sources/SYNWAVE-BROADCAST" ] && [ -d "$sources/SYNWAVE-CONTROL" ]; then
  parts="$(mktemp -d)"
  mkdir "$parts/broadcast" "$parts/control"
  (cd "$sources/SYNWAVE-BROADCAST" && cargo build --release --locked)
  cp "$sources/SYNWAVE-BROADCAST/target/release/synwave-fm" "$sources/SYNWAVE-BROADCAST/target/release/synwave-broadcastd" "$parts/broadcast/"
  (cd "$sources/SYNWAVE-CONTROL" && cmake -S . -B build -DCMAKE_BUILD_TYPE=Release && cmake --build build --target synwave-supervisor-sim -j 4)
  cp "$sources/SYNWAVE-CONTROL/build/synwave-supervisor-sim" "$parts/control/"
  cp "$sources/SYNWAVE-CONTROL/tests/transmitter_limits_example.cfg" "$parts/control/limits.example.cfg"
  for part in broadcast control; do
    number="$(version "$sources/SYNWAVE-${part^^}/synwave.project.json")"
    echo "$number" > "$parts/$part/VERSION"
    (cd "$parts/$part" && tar -czf "$out/synwave/synwave-$part-$number.tgz" -- *)
  done
  rm -rf "$parts"
fi
# The parts of the DAB+ chain, built for this processor and packed by the script of each repository.
for name in SYNWAVE-MUX SYNWAVE-ENCODER SYNWAVE-TOOLS; do
  [ -d "$sources/$name" ] || continue
  case "$name" in
    SYNWAVE-MUX) from=.; targets="synwave-muxd synwave-leveller" ;;
    SYNWAVE-ENCODER) from=.; targets="synwave-encoderd synwave-aacenc" ;;
    *) from=src/native; targets=synwave-rx ;;
  esac
  processor=arm64
  [ "$(uname -m)" = aarch64 ] || processor=amd64
  # shellcheck disable=SC2086
  (cd "$sources/$name" && cmake -S "$from" -B build -DCMAKE_BUILD_TYPE=Release > /dev/null && cmake --build build --target $targets -j 4 > /dev/null &&
    python3 tools/make_package.py --build build --out "$out/synwave" --arch "$processor")
done
cp "$sources/SYNWAVE-SERVER/tools/sign_package.mjs" "$sources/SYNWAVE-INFRA/scripts/backup_machine.py" "$out/synwave/"
[ -z "$only" ] || exit 0
cd "$sources/NEXUSWAVE-SERVER"
tar -czf "$out/nexuswave/nexuswave-server-$(version nexuswave.project.json).tgz" dist package.json package-lock.json LICENSE
cp -r deploy "$out/nexuswave/deploy"
cp tools/sign_package.mjs "$out/nexuswave/"
cd "$sources/NEXUSWAVE-STUDIO"
tar -czf "$out/nexuswave/nexuswave-studio-$(version nexuswave.project.json).tgz" dist LICENSE
(cd "$out/nexuswave" && sha256sum -- *.tgz > SHA256SUMS)
