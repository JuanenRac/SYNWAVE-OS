#!/usr/bin/env bash
# SYNWAVE - tests/upgrade_rehearsal/run.sh
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# Upgrade from the latest published release to main, on arm64 Debian trixie with systemd in a container. The installer of
# this checkout is the one under test; the previous installation is made with the installer and the packages of the latest
# releases. Usage: run.sh <new work folder>. Needs gh (GH_TOKEN), git, node, npm, python3 and docker.
set -euo pipefail
repo="$(cd "$(dirname "$0")/../.." && pwd)"
work="$(mkdir -p "$1" && cd "$1" && pwd)"
owner="${GITHUB_REPOSITORY_OWNER:-JuanenRac}"
branch="${BRANCH:-main}"
mkdir "$work/sources" "$work/previous" "$work/packages"
mkdir "$work/packages/previous" "$work/packages/current" "$work/packages/broken"

latest() { gh release view -R "$owner/$1" --json tagName --jq .tagName; }
field() { python3 -c 'import json, sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["version"])' "$1"; }

# The published packages, checked against the checksums of their release.
for name in SERVER STUDIO; do
  tag="$(latest "SYNWAVE-$name")"
  echo "previous SYNWAVE-$name: $tag"
  folder="$work/previous/$name"
  mkdir "$folder"
  gh release download "$tag" -R "$owner/SYNWAVE-$name" -p '*.tgz' -p SHA256SUMS -D "$folder"
  (cd "$folder" && sha256sum -c --ignore-missing SHA256SUMS)
  cp "$folder"/*.tgz "$work/packages/previous/"
done
tag="$(latest SYNWAVE-OS)"
echo "previous SYNWAVE-OS: $tag"
git clone --quiet --depth 1 --branch "$tag" "https://github.com/$owner/SYNWAVE-OS" "$work/previous/os"

# Main of the programs (or the branch of the same name where there is one).
for name in SYNWAVE-SERVER SYNWAVE-STUDIO SYNWAVE-INFRA; do
  url="https://github.com/$owner/$name"
  ref=main
  if git ls-remote --exit-code --heads "$url" "refs/heads/$branch" > /dev/null; then ref="$branch"; fi
  git clone --quiet --depth 1 --branch "$ref" "$url" "$work/sources/$name"
  echo "$name $ref $(git -C "$work/sources/$name" rev-parse --short HEAD)"
done

# A release raises the version. Until it does, main carries the published number and the installer would keep what is
# there, so the build gets the next one.
for part in server studio; do
  source="$work/sources/SYNWAVE-${part^^}"
  published="$(basename "$work"/packages/previous/synwave-"$part"-*.tgz .tgz)"
  published="${published#synwave-"$part"-}"
  version="$(field "$source/synwave.project.json")"
  if [ "$(printf '%s\n%s\n' "$version" "$published" | sort -V | tail -n 1)" = "$published" ]; then
    next="${published%.*}.$((${published##*.} + 1))"
    echo "$part: main says $version, $published is published: built as $next"
    (cd "$source" && npm version "$next" --no-git-tag-version --allow-same-version > /dev/null)
    sed -i "s/\"version\": \"$version\"/\"version\": \"$next\"/" "$source/synwave.project.json"
    if [ "$part" = server ]; then
      sed -i "s/\"${version//./\\.}\"/\"$next\"/" "$source/src/status.ts"
      grep -qF "\"$next\"" "$source/src/status.ts"
    fi
    version="$next"
  fi
  (cd "$source" && npm ci --ignore-scripts --no-audit --no-fund && npm run build)
  if [ "$part" = server ]; then content=(dist package.json package-lock.json LICENSE); else content=(dist LICENSE); fi
  tar -C "$source" -czf "$work/packages/current/synwave-$part-$version.tgz" "${content[@]}"
done

# A newer server that stops at once, for an upgrade that has to be undone.
server="$(echo "$work"/packages/current/synwave-server-*.tgz)"
version="$(basename "$server" .tgz)"
version="${version#synwave-server-}"
broken="${version%.*}.$((${version##*.} + 1))"
mkdir "$work/repack"
tar -xzf "$server" -C "$work/repack"
jq --arg v "$broken" '.version = $v' "$work/repack/package.json" > "$work/package.json"
mv "$work/package.json" "$work/repack/package.json"
echo 'process.exit(1);' > "$work/repack/dist/server.mjs"
tar -C "$work/repack" -czf "$work/packages/broken/synwave-server-$broken.tgz" dist package.json package-lock.json LICENSE
cp "$work"/packages/current/synwave-studio-*.tgz "$work/packages/broken/"
cp "$work/sources/SYNWAVE-SERVER/tools/sign_package.mjs" "$work/sources/SYNWAVE-INFRA/scripts/backup_machine.py" "$work/packages/"

docker build --tag cm5-standin "$repo/tests/cm5_rehearsal"
docker run --detach --name upgrade --hostname cm5 --privileged --cgroupns=host \
  --volume /sys/fs/cgroup:/sys/fs/cgroup:rw --tmpfs /run --tmpfs /run/lock \
  --add-host synwave.test:127.0.0.1 --volume "$repo:/work:ro" --volume "$work/previous/os:/previous-os:ro" \
  --volume "$work/packages:/packages:ro" cm5-standin
docker exec upgrade bash /work/tests/upgrade_rehearsal/inside.sh
