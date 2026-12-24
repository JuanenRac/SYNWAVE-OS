#!/usr/bin/env bash
# SYNWAVE - tests/upgrade_rehearsal/inside.sh
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# Runs as root in the stand-in of the compute module: previous release with data, copy, upgrade, way back, restore and
# upgrade again. Every key, password and certificate is made here for this run.
set -euo pipefail
node=/opt/node22/bin/node
archive="$(echo /opt/node-archive/node-v22.*.tar.xz)"
archive_sha="$(cat /opt/node-archive/sha256)"
url=https://synwave.test:8471
ca=/etc/synwave/tls/server.crt
password="rehearsal-$(cat /etc/machine-id)"
copy=/root/before-upgrade.tgz

step() { printf '\n=== %s\n' "$*"; }
die() { echo "FAILED: $*" >&2; exit 1; }
is() { [ "$1" = "$2" ] || die "$3: got '$1', expected '$2'"; }

for _ in $(seq 1 60); do
  case "$(systemctl is-system-running 2>/dev/null || true)" in running | degraded) break ;; esac
  sleep 1
done

step "packages signed with a key of this run"
openssl genpkey -algorithm ed25519 -out /root/key.pem
public=""
for kind in previous current broken; do
  mkdir "/root/$kind"
  cp /packages/"$kind"/*.tgz "/root/$kind/"
  public="$("$node" /packages/sign_package.mjs --key /root/key.pem /root/"$kind"/*.tgz | sed -n 's/^public key: //p')"
done
rm /root/key.pem
version_of() { local file; file="$(basename "$(echo /root/"$1"/synwave-server-*.tgz)" .tgz)"; echo "${file#synwave-server-}"; }
old="$(version_of previous)"
new="$(version_of current)"
echo "upgrade $old -> $new"

install() { # installer folder, packages, options
  python3 "$1/install_cm5.py" --packages "/root/$2" --public-host synwave.test --public-key "$public" --apply --https "${@:3}"
}
running() { curl -fsS --retry 30 --retry-delay 1 --retry-all-errors --cacert "$ca" "$url/api/health" | jq -er .version; }
# A refused read says which route and why.
get() {
  local body
  if ! body="$(curl -sS --fail-with-body --retry 10 --retry-delay 1 --retry-connrefused --cacert "$ca" -H "authorization: Bearer $session" "$url/api/v1/$1")"; then
    echo "GET /api/v1/$1 refused: $body" >&2
    return 22
  fi
  printf '%s\n' "$body"
}
sign_in() { # user
  session="$(curl -fsS --retry 30 --retry-delay 1 --retry-connrefused --cacert "$ca" -H 'content-type: application/json' \
    -d "{\"user\":\"$1\",\"password\":\"$password\"}" "$url/api/auth/login" | jq -er .data.token)"
}
add_user() { # token of an administrator, name, role
  curl -fsS --cacert "$ca" -H "authorization: Bearer $1" -H 'content-type: application/json' \
    -d "{\"name\":\"$2\",\"role\":\"$3\",\"password\":\"$password\"}" "$url/api/admin/users" > /dev/null
}
# The station name of the first FM channel, written through the API like an operator does: no role includes another, so
# the writing is done by the operator and the reading of the audit by the administrator.
station() { get settings | jq -r '.data.values["fm.1.rds_ps"]'; }
set_station() {
  local generation body
  sign_in operator1
  generation="$(get settings | jq -er .data.generation)"
  body="$(jq -n --arg id "$(cat /proc/sys/kernel/random/uuid)" --arg at "$(date -u +%Y-%m-%dT%H:%M:%SZ)" --arg ps "$1" --argjson g "$generation" \
    '{command_id: $id, actor: "operator1", target: "settings", action: "settings.write", timestamp_utc: $at,
      parameters: {base_generation: $g, changes: {"fm.1.rds_ps": $ps}}}')"
  curl -fsS --cacert "$ca" -H "authorization: Bearer $session" -H 'content-type: application/json' -d "$body" "$url/api/v1/settings" > /dev/null
  is "$(station)" "$1" "the station name just written"
  sign_in rehearsal
}
# One line for each setting an operator wrote, as the audit tells it.
written() { get audit/events | jq -r '.data.entries[] | select(.action == "settings.write") | .timestamp_utc + " " + .actor'; }
audit_intact() { is "$(get audit/verify | jq -r .data.intact)" true "the chain of the audit, $1"; }
lost_lines() { comm -23 <(sort "$1") <(written | sort); }
kept() { sha256sum /etc/synwave/security.json /etc/synwave/first-admin-token "$ca" /etc/synwave/tls/server.key; }
all_active() {
  for unit in synwave-server synwave-web; do
    for _ in $(seq 1 30); do systemctl is-active --quiet "$unit" && break; sleep 1; done
    systemctl is-active --quiet "$unit" || die "$unit is not active"
  done
}
# What has to be there after every change of version.
check() { # expected version, expected station name, moment
  all_active
  is "$(running)" "$1" "version $3"
  sign_in rehearsal
  is "$(station)" "$2" "station name $3"
  [ -z "$(lost_lines /root/audit-old)" ] || die "lines of the audit are gone $3: $(lost_lines /root/audit-old)"
  audit_intact "$3"
  [ "$(kept)" = "$(cat /root/kept)" ] || die "keys or the certificate changed $3"
  [ -z "$(find -L /var/lib/synwave/data -name 'state.json.*' ! -name '*.before-database')" ] || die "the state was set aside $3"
}

step "the previous release, installed with its own installer"
install /previous-os/tools previous --node-archive "$archive" --node-sha256 "$archive_sha"
all_active
is "$(running)" "$old" "installed version"

step "accounts and settings on the previous release"
token="$(cat /etc/synwave/first-admin-token)"
add_user "$token" rehearsal administrator
add_user "$token" operator1 operator
sign_in rehearsal
set_station BEFORE
written > /root/audit-old
[ -s /root/audit-old ] || die "the write is not in the audit"
kept > /root/kept

step "copy of settings and state before the upgrade"
systemctl stop synwave-server
python3 /packages/backup_machine.py create "$copy" --data
python3 /packages/backup_machine.py check "$copy"
systemctl start synwave-server
check "$old" BEFORE "after the copy"

step "an upgrade whose server stops at once is undone"
if install /work/tools broken; then die "a broken upgrade was accepted"; fi
check "$old" BEFORE "after a failed upgrade"

step "upgrade to main"
install /work/tools current
check "$new" BEFORE "after the upgrade"
[ -s /var/lib/synwave-update/data-before-upgrade/users.json ] || die "the installer kept no copy of the state"
set_station AFTER
add_user "$session" later operator
sign_in later
sign_in rehearsal
written > /root/audit-new

step "way back with the previous programs; what was written since stays"
python3 /work/tools/manage_cm5.py rollback --apply
check "$old" AFTER "after the way back"
[ -z "$(lost_lines /root/audit-new)" ] || die "the previous version lost lines of the audit: $(lost_lines /root/audit-new)"
sign_in later

step "restore the copy taken before the upgrade"
systemctl stop synwave-server
python3 /packages/backup_machine.py restore "$copy" --apply
systemctl start synwave-server
check "$old" BEFORE "after the restore"
curl -fsS --cacert "$ca" -H "authorization: Bearer $session" "$url/api/admin/users" > /root/users.json
jq -e '[.data.users[].name] | sort == ["operator1", "rehearsal"]' /root/users.json > /dev/null || die "the accounts are not those of the copy: $(cat /root/users.json)"

step "upgrade again"
install /work/tools current
check "$new" BEFORE "after the second upgrade"

journalctl -u synwave-server -u synwave-web --no-pager | tail -n 30
echo "REHEARSAL=PASS (upgrade from the published release, copy, way back, restore)"
