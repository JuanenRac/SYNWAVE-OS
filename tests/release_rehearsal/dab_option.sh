#!/usr/bin/env bash
# SYNWAVE - tests/release_rehearsal/dab_option.sh
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# Prints --unsigned-dab while the signed package of the latest release of SYNWAVE-MUX has no installer yet, so that the
# rehearsal of the published releases can set up the stations; prints nothing once it has one. Only for the rehearsal.
set -euo pipefail
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
curl -fsSL ${GITHUB_TOKEN:+-H "Authorization: Bearer $GITHUB_TOKEN"} -o "$work/release.json" \
  https://api.github.com/repos/JuanenRac/SYNWAVE-MUX/releases/latest
address="$(python3 -c 'import json, re, sys; print(next(a["browser_download_url"] for a in json.load(open(sys.argv[1]))["assets"] if re.fullmatch(r"synwave-mux-[0-9.]+\.tgz", a["name"])))' "$work/release.json")"
curl -fsSL -o "$work/package.tgz" "$address"
tar -tzf "$work/package.tgz" > "$work/names"
grep -qx install_stations.sh "$work/names" || echo --unsigned-dab
