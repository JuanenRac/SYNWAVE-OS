#!/usr/bin/env bash
# SYNWAVE - tests/release_rehearsal/inside.sh
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# Runs as root in the stand-in of the compute module with the published releases: "inside.sh clean", "inside.sh both" or
# "inside.sh upgrade <name of an older installation> [dab]". Keys and passwords of the older installation are made for the run.
set -euo pipefail
node=/opt/node22/bin/node
url=https://synwave.test:8471
ca=/etc/synwave/tls/server.crt
password="rehearsal-$(cat /etc/machine-id)"
# The DAB+ chain has a rehearsal of its own (tests/dab_rehearsal); here one update takes it along ("dab").
update="python3 /work/tools/update_cm5.py --public-host synwave.test --lan --no-dab"

step() { printf '\n=== %s\n' "$*"; }
die() { echo "FAILED: $*" >&2; exit 1; }
is() { [ "$1" = "$2" ] || die "$3: got '$1', expected '$2'"; }
running() { curl -fsS --retry 30 --retry-delay 1 --retry-all-errors --cacert "$ca" "$url/api/health" | jq -er .version; }
sign_in() {
  curl -fsS --retry 30 --retry-delay 1 --retry-connrefused --cacert "$ca" -H 'content-type: application/json' \
    -d "{\"user\":\"rehearsal\",\"password\":\"$password\"}" "$url/api/auth/login" | jq -er .data.token > /dev/null
}
first_account() {
  curl -fsS --cacert "$ca" -H "authorization: Bearer $(cat /etc/synwave/first-admin-token)" -H 'content-type: application/json' \
    -d "{\"name\":\"rehearsal\",\"role\":\"administrator\",\"password\":\"$password\"}" "$url/api/admin/users" > /dev/null
}
kept() { sha256sum /etc/synwave/security.json "$ca" /etc/synwave/tls/server.key /etc/synwave/web.env; }

for _ in $(seq 1 60); do
  case "$(systemctl is-system-running 2>/dev/null || true)" in running | degraded) break ;; esac
  sleep 1
done

if [ "${1:-}" = clean ]; then
  step "the plan changes nothing"
  $update
  [ ! -e /opt/synwave ] || die "a plan wrote something"

  step "one command installs the latest releases"
  $update --apply
  python3 /work/tools/update_cm5.py --check
  python3 -c 'import ctypes; ctypes.CDLL("libfaad.so.2")' || die "libfaad2 was not installed"
  first_account
  sign_in
  kept > /root/kept

  step "the same command again keeps everything"
  $update --apply
  sign_in
  [ "$(kept)" = "$(cat /root/kept)" ] || die "a second run changed settings or certificates"

  step "no version to go back to yet: said, nothing changed"
  if $update --rollback --apply; then die "a way back without a previous version"; fi
  python3 /work/tools/update_cm5.py --check
  /usr/bin/node -v | grep -q '^v20\.' || die "the Node.js of the system changed"
  echo "REHEARSAL=PASS (clean installation of the published releases)"
  exit 0
fi

if [ "${1:-}" = both ]; then
  step "SYNWAVE and NEXUSWAVE on the same machine, each with its one command"
  $update --apply
  python3 /older/nexuswave/deploy/update.py --lan --apply
  python3 /older/nexuswave/deploy/update.py --check
  python3 /work/tools/update_cm5.py --check
  /usr/bin/node -v | grep -q '^v20\.' || die "the Node.js of the system changed"
  echo "REHEARSAL=PASS (both ecosystems, published releases)"
  exit 0
fi

folder="/older/${2:?the older installation}"
# Its stations service is switched on: the report at the end reads it.
[ "${3:-}" != dab ] || update="${update% --no-dab} --start-stations $(bash /work/tests/release_rehearsal/dab_option.sh)"
step "an older installation ($2), made with the installer of its time"
openssl genpkey -algorithm ed25519 -out /root/key.pem
mkdir /root/older
cp "$folder"/packages/*.tgz /root/older/
public="$("$node" /older/sign_package.mjs --key /root/key.pem /root/older/*.tgz | sed -n 's/^public key: //p')"
rm /root/key.pem
python3 "$folder/os/tools/install_cm5.py" --packages /root/older --public-host synwave.test --public-key "$public" --apply --https \
  --https-bind 0.0.0.0 --node-archive "$(echo /opt/node-archive/node-v22.*.tar.xz)" --node-sha256 "$(cat /opt/node-archive/sha256)"
old="$(running)"
first_account
sign_in
kept > /root/kept

step "one command updates it to the latest releases"
$update --apply
new="$(running)"
[ "$new" != "$old" ] || die "the version did not change from $old"
sign_in
[ "$(kept)" = "$(cat /root/kept)" ] || die "keys, certificate or HTTPS address changed"

step "back to the version before, and forward again"
$update --rollback --apply
is "$(running)" "$old" "version after the way back"
sign_in
$update --apply
is "$(running)" "$new" "version after updating again"
sign_in
[ "$(kept)" = "$(cat /root/kept)" ] || die "keys, certificate or HTTPS address changed"

step "the report of the machine, without secrets"
python3 /work/tools/diagnose_cm5.py | tee /root/report.txt
grep -q "^== end" /root/report.txt || die "the report is not whole"
if grep -qF -f /etc/synwave/first-admin-token /root/report.txt; then die "the report holds a token"; fi
if [ "${3:-}" = dab ]; then
  if grep -qF -f /etc/synwave/stations-token /root/report.txt; then die "the report holds the stations token"; fi
  grep -q "^multiplexer: " /root/report.txt || die "the report does not tell the multiplexer"
fi
echo "REHEARSAL=PASS (update $old -> $new, way back and again)"
