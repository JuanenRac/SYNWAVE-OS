#!/usr/bin/env bash
# SYNWAVE - tests/cm5_rehearsal/inside.sh
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# Runs as root inside the stand-in of the compute module: "inside.sh install" and, after a restart, "inside.sh rebooted".
# Every key, password and certificate is made here for this run and thrown away with the container.
set -euo pipefail
here=/work/tests
node=/opt/node22/bin/node
syn=https://synwave.test:8471
nex=https://nexuswave.test:18543
synca=/etc/synwave/tls/server.crt
nexca=/opt/nexuswave/etc/tls/server.crt
password="rehearsal-$(cat /etc/machine-id)"
services="synwave-server synwave-web nexuswave-server nexuswave-web nexuswave-maintenance neighbours"

step() { printf '\n=== %s\n' "$*"; }
die() { echo "FAILED: $*" >&2; exit 1; }
status() { curl -s -o /dev/null -w '%{http_code}' "$@"; }
is() { [ "$1" = "$2" ] || die "$3: got '$1', expected '$2'"; }

wait_boot() {
  for _ in $(seq 1 60); do
    case "$(systemctl is-system-running 2>/dev/null || true)" in running | degraded) return ;; esac
    sleep 1
  done
  die "systemd did not finish starting"
}

all_active() {
  for unit in $services; do
    for _ in $(seq 1 30); do systemctl is-active --quiet "$unit" && break; sleep 1; done
    systemctl is-active --quiet "$unit" || die "$unit is not active"
  done
  sleep 5
  for unit in $services; do
    is "$(systemctl show -p NRestarts --value "$unit")" 0 "restarts of $unit"
  done
  is "$(systemctl --failed --no-legend | wc -l)" 0 "failed units"
}

check_ports() {
  ss -ltnp
  for address in 127.0.0.1:8470 127.0.0.1:18190 0.0.0.0:8471 0.0.0.0:18543; do
    ss -ltnH | awk '{print $4}' | grep -qx "$address" || die "nothing listens on $address"
  done
  for port in 80 443 1883 8443 18080 18081 18090 18883; do
    ss -ltnpH "sport = :$port" | grep -q python3 || die "port $port left its owner"
  done
}

check_nodes() {
  for unit in synwave-server synwave-web nexuswave-server nexuswave-web nexuswave-maintenance; do
    pid="$(systemctl show -p MainPID --value "$unit")"
    is "$(readlink "/proc/$pid/exe")" "$node" "node of $unit"
    case "$unit" in
      nexuswave-maintenance) ;;
      *) [ "$(ps -o uid= -p "$pid" | tr -d ' ')" != 0 ] || die "$unit runs as root" ;;
    esac
  done
  /usr/bin/node -v | grep -q '^v20\.' || die "the Node.js of the system changed"
}

syn_login() {
  curl -fsS --cacert "$synca" -H 'content-type: application/json' -d "{\"user\":\"rehearsal\",\"password\":\"$password\"}" "$syn/api/auth/login" | jq -er .data.token
}
nex_login() {
  curl -fsS --cacert "$nexca" -H 'content-type: application/json' -d "{\"name\":\"rehearsal\",\"password\":\"$password\"}" "$nex/api/v1/login" | jq -er .token
}

check_login_is_needed() {
  is "$(status --cacert "$synca" "$syn/api/health")" 200 "SYNWAVE health"
  for path in telemetry alarms configs system me; do
    is "$(status --cacert "$synca" "$syn/api/v1/$path")" 401 "SYNWAVE $path without signing in"
  done
  is "$(status --cacert "$nexca" "$nex/healthz")" 200 "NEXUSWAVE health"
  for path in nodes chain info; do
    is "$(status --cacert "$nexca" "$nex/api/v1/$path")" 401 "NEXUSWAVE $path without signing in"
  done
  # No plain HTTP on the HTTPS ports.
  is "$(status --max-time 5 http://127.0.0.1:8471/api/health || true)" 000 "plain HTTP on 8471"
  is "$(status --max-time 5 http://127.0.0.1:18543/healthz || true)" 000 "plain HTTP on 18543"
}

check_sessions() {
  synsession="$(syn_login)"
  nexsession="$(nex_login)"
  is "$(status --cacert "$synca" -H "authorization: Bearer $synsession" "$syn/api/v1/telemetry")" 200 "SYNWAVE read signed in"
  is "$(status --cacert "$nexca" -H "authorization: Bearer $nexsession" "$nex/api/v1/nodes")" 200 "NEXUSWAVE read signed in"
  curl -fsS --cacert "$synca" "$syn/" | grep -qi '<!doctype html>' || die "SYNWAVE Studio is not served"
  curl -fsS --cacert "$nexca" "$nex/" | grep -qi '<!doctype html>' || die "NEXUSWAVE Studio is not served"
  NODE_EXTRA_CA_CERTS="$synca" "$node" "$here/cm5_rehearsal/socket.mjs" wss://synwave.test:8471/ws "$syn" "" \
    "{\"type\":\"auth\",\"token\":\"$synsession\"}" '"snapshot"' || die "SYNWAVE live channel over HTTPS"
  if NODE_EXTRA_CA_CERTS="$synca" "$node" "$here/cm5_rehearsal/socket.mjs" wss://synwave.test:8471/ws "$syn" "" \
    '{"type":"auth","token":"wrong"}' '"snapshot"'; then die "SYNWAVE live channel open without signing in"; fi
  NODE_EXTRA_CA_CERTS="$nexca" "$node" "$here/cm5_rehearsal/socket.mjs" wss://nexuswave.test:18543/api/v1/events "$nex" \
    "Bearer $nexsession" "" '"state"' || die "NEXUSWAVE event socket over HTTPS"
  if NODE_EXTRA_CA_CERTS="$nexca" "$node" "$here/cm5_rehearsal/socket.mjs" wss://nexuswave.test:18543/api/v1/events "$nex" \
    "" "" '"state"'; then die "NEXUSWAVE event socket open without signing in"; fi
}

kept() {
  sha256sum /etc/synwave/*.env /etc/synwave/security.json "$synca" /etc/synwave/tls/server.key \
    /opt/nexuswave/etc/*.env "$nexca" /opt/nexuswave/etc/tls/server.key
}

wait_boot
cp /packages/nexuswave/*.tgz /packages/nexuswave/SHA256SUMS /root/

if [ "${1:-}" = rebooted ]; then
  step "after a restart of the machine"
  all_active
  check_ports
  check_nodes
  check_login_is_needed
  check_sessions
  [ "$(kept)" = "$(cat /root/kept)" ] || die "settings or certificates changed"
  echo "REHEARSAL=PASS (after restart)"
  exit 0
fi

step "the machine"
cat /etc/os-release | head -n 3; uname -m; /usr/bin/node -v; "$node" -v; systemctl --version | head -n 1
systemctl is-active --quiet neighbours || die "the stand-in of the other software is not running"

step "SYNWAVE packages signed with a key of this run"
openssl genpkey -algorithm ed25519 -out /root/rehearsal-key.pem
cp /packages/synwave/*.tgz /root/
mkdir -p /root/synwave && mv /root/synwave-*.tgz /root/synwave/
public="$("$node" /packages/synwave/sign_package.mjs --key /root/rehearsal-key.pem /root/synwave/*.tgz | sed -n 's/^public key: //p')"
rm /root/rehearsal-key.pem

install_synwave() {
  python3 /work/tools/install_cm5.py --packages /root/synwave --public-host synwave.test --public-key "$public" "$@"
}
install_nexuswave() {
  bash /packages/nexuswave/deploy/install.sh "$@"
}
nexargs=(--server "$(ls /root/nexuswave-server-*.tgz)" --studio "$(ls /root/nexuswave-studio-*.tgz)")

step "without --node the old Node.js of the system is refused"
if install_synwave --apply; then die "SYNWAVE accepted Node.js 20"; fi
if install_nexuswave "${nexargs[@]}"; then die "NEXUSWAVE accepted Node.js 20"; fi
[ ! -e /opt/synwave ] && [ ! -e /opt/nexuswave ] || die "a refused installation wrote something"

step "ports of other software are refused"
if install_synwave --node "$node" --https-port 18543 --apply; then die "SYNWAVE took a port of NEXUSWAVE"; fi
if install_nexuswave --node "$node" --https-port 8471 "${nexargs[@]}"; then die "NEXUSWAVE took a port of SYNWAVE"; fi

step "SYNWAVE: plan, install on this computer only, then open HTTPS to the network"
install_synwave --node "$node" --plan --https
[ ! -e /opt/synwave ] || die "a plan wrote something"
install_synwave --node "$node" --apply --start | tee /root/syn1.log
install_synwave --apply --https --https-bind 0.0.0.0 | tee /root/syn2.log

step "NEXUSWAVE: plan, then install beside it"
install_nexuswave --plan --lan --node "$node" --name nexuswave.test "${nexargs[@]}"
[ ! -e /opt/nexuswave ] || die "a plan wrote something"
install_nexuswave --lan --node "$node" --name nexuswave.test "${nexargs[@]}" | tee /root/nex1.log

step "no token was printed"
syntoken="$(cat /etc/synwave/first-admin-token)"
nextoken="$(sed -n 's/^NEXUSWAVE_ADMIN_TOKEN=//p' /opt/nexuswave/etc/server.env)"
[ -n "$syntoken" ] && [ -n "$nextoken" ] || die "a first administrator token is missing"
if grep -qF -e "$syntoken" -e "$nextoken" /root/*.log; then die "a token was printed"; fi
for file in /etc/synwave/first-admin-token /etc/synwave/security.json /etc/synwave/tls/server.key /opt/nexuswave/etc/tls/server.key; do
  is "$(stat -c '%a %U' "$file")" "600 root" "$file"
done

step "both at once"
all_active
check_ports
check_nodes
check_login_is_needed

step "first accounts, sign in, live channels"
is "$(status --cacert "$synca" -H "authorization: Bearer $syntoken" -H 'content-type: application/json' \
  -d "{\"name\":\"rehearsal\",\"role\":\"administrator\",\"password\":\"$password\"}" "$syn/api/admin/users")" 200 "SYNWAVE first account"
is "$(status --cacert "$nexca" -H "authorization: Bearer $nextoken" -H 'content-type: application/json' \
  -d "{\"name\":\"rehearsal\",\"role\":\"admin\",\"password\":\"$password\"}" "$nex/api/v1/users")" 201 "NEXUSWAVE first account"
check_sessions

step "a second run of both installers keeps settings, certificates and accounts"
kept > /root/kept
install_synwave --apply --https
install_nexuswave "${nexargs[@]}"
[ "$(kept)" = "$(cat /root/kept)" ] || die "a second run changed settings or certificates"
all_active
check_ports
check_nodes
check_sessions

step "journal"
journalctl -u synwave-server -u synwave-web -u nexuswave-server -u nexuswave-web -u nexuswave-maintenance --no-pager | tail -n 40
echo "REHEARSAL=PASS (installation)"
