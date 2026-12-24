#!/usr/bin/env bash
# SYNWAVE - tools/build_image.sh
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# Builds the base root file system of the compute module: Debian trixie arm64 with the packages of image_packages.txt.
#
#   sudo tools/build_image.sh <output folder>          (needs mmdebstrap, on an arm64 machine)
#
# It writes rootfs.tar, packages.txt (name and version) and files.txt (mode, owner and name). It is a root file system,
# not a bootable card: kernel, boot loader and partitions of the board are not here. SYNWAVE itself is installed on it
# with install_cm5.py, so that every machine gets its own certificate and first administrator.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
[ $# -eq 1 ] || { echo "usage: $0 <output folder>" >&2; exit 2; }
out="$(mkdir -p "$1" && cd "$1" && pwd)"
export SOURCE_DATE_EPOCH="${SOURCE_DATE_EPOCH:-1767225600}"
packages="$(grep -v '^#' "$here/image_packages.txt" | tr -d '\r' | paste -sd, -)"
mmdebstrap --mode=root --variant=minbase --include="$packages" \
  --aptopt='APT::Install-Recommends "false"' \
  --customize-hook='chroot "$1" systemctl mask apt-daily.timer apt-daily-upgrade.timer' \
  trixie "$out/rootfs.tar" \
  "deb http://deb.debian.org/debian trixie main" \
  "deb http://deb.debian.org/debian trixie-updates main" \
  "deb http://security.debian.org/debian-security trixie-security main"
tar -xOf "$out/rootfs.tar" ./var/lib/dpkg/status \
  | awk '$1 == "Package:" { name = $2 } $1 == "Version:" { print name, $2 }' | LC_ALL=C sort > "$out/packages.txt"
tar --numeric-owner -tvf "$out/rootfs.tar" \
  | awk '{ line = $1 " " $2; for (i = 6; i <= NF; i++) line = line " " $i; print line }' | LC_ALL=C sort -k 3 > "$out/files.txt"
(cd "$out" && sha256sum rootfs.tar > rootfs.tar.sha256)
echo "IMAGE=PASS packages=$(wc -l < "$out/packages.txt") files=$(wc -l < "$out/files.txt")"
