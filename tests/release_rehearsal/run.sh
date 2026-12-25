#!/usr/bin/env bash
# SYNWAVE - tests/release_rehearsal/run.sh
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# Installs the latest published releases with the one command on a clean stand-in of the compute module (arm64 Debian
# trixie with systemd), and updates older installations with it. The older packages are built from their tags and signed
# with a key of the run, since only the latest release keeps its files.
# Usage: run.sh <new work folder>. Needs git, node, npm and docker.
set -euo pipefail
repo="$(cd "$(dirname "$0")/../.." && pwd)"
work="$(mkdir -p "$1" && cd "$1" && pwd)"
owner="${GITHUB_REPOSITORY_OWNER:-JuanenRac}"
mkdir "$work/older"

clone() { git clone --quiet --depth 1 --branch "$2" "https://github.com/$owner/$1" "$3"; }

# name: tag of the server, tag of Studio, tag of the installer
while read -r name server studio os; do
  mkdir -p "$work/older/$name/packages"
  clone SYNWAVE-OS "$os" "$work/older/$name/os"
  for part in server studio; do
    tag="$server"
    [ "$part" = server ] || tag="$studio"
    source="$work/$name-$part"
    clone "SYNWAVE-${part^^}" "$tag" "$source"
    (cd "$source" && npm ci --ignore-scripts --no-audit --no-fund && npm run build)
    if [ "$part" = server ]; then content=(dist package.json package-lock.json LICENSE); else content=(dist LICENSE); fi
    tar -C "$source" -czf "$work/older/$name/packages/synwave-$part-${tag#v}.tgz" "${content[@]}"
  done
done <<'OLDER'
first v0.0.3 v0.0.3 v0.0.2
later v0.0.4 v0.0.3 v0.0.3
last v0.0.6 v0.0.5 v0.0.3
prev v0.0.7 v0.0.6 v0.0.4
OLDER
clone SYNWAVE-SERVER main "$work/sign"
cp "$work/sign/tools/sign_package.mjs" "$work/older/"
# The one command of the other ecosystem that may share the machine.
clone NEXUSWAVE-SERVER main "$work/older/nexuswave"

# NEXUSWAVE as it was one release ago, for the step by step rehearsal (guide.sh).
nexprev=v0.0.5
mkdir -p "$work/older/nexus-prev/packages"
for part in server studio; do
  source="$work/nexus-prev-$part"
  clone "NEXUSWAVE-${part^^}" "$nexprev" "$source"
  (cd "$source" && npm ci --ignore-scripts --no-audit --no-fund && npm run build)
  if [ "$part" = server ]; then content=(dist package.json package-lock.json LICENSE); else content=(dist LICENSE); fi
  tar -C "$source" -czf "$work/older/nexus-prev/packages/nexuswave-$part-${nexprev#v}.tgz" "${content[@]}"
done
cp -r "$work/nexus-prev-server/deploy" "$work/older/nexus-prev/"
cp "$work/nexus-prev-server/tools/sign_package.mjs" "$work/older/nexus-prev/"

docker build --tag cm5-standin "$repo/tests/cm5_rehearsal"
failed=()
for case in upgrade clean; do
  echo "##### guide $case"
  docker run --detach --name cm5 --hostname cm5 --privileged --cgroupns=host \
    --volume /sys/fs/cgroup:/sys/fs/cgroup:rw --tmpfs /run --tmpfs /run/lock \
    --volume "$repo:/work:ro" --volume "$work/older:/older:ro" cm5-standin
  docker exec --env GITHUB_TOKEN cm5 bash /work/tests/release_rehearsal/guide.sh "$case" || failed+=("guide $case")
  docker restart cm5 > /dev/null
  sleep 5
  docker exec --env GITHUB_TOKEN cm5 bash /work/tests/release_rehearsal/guide.sh after "$case" || failed+=("guide after $case")
  docker exec cm5 journalctl --no-pager -p warning -n 60 || true
  docker rm --force cm5 > /dev/null
done
for case in "clean" "both" "upgrade first" "upgrade later" "upgrade last dab"; do
  echo "##### $case"
  docker run --detach --name cm5 --hostname cm5 --privileged --cgroupns=host \
    --volume /sys/fs/cgroup:/sys/fs/cgroup:rw --tmpfs /run --tmpfs /run/lock \
    --add-host synwave.test:127.0.0.1 --volume "$repo:/work:ro" --volume "$work/older:/older:ro" cm5-standin
  # shellcheck disable=SC2086
  docker exec --env GITHUB_TOKEN cm5 bash /work/tests/release_rehearsal/inside.sh $case || failed+=("$case")
  docker rm --force cm5 > /dev/null
done
if [ "${#failed[@]}" -ne 0 ]; then
  printf 'FAILED CASE: %s\n' "${failed[@]}"
  exit 1
fi
