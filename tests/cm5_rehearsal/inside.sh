#!/usr/bin/env bash
# SYNWAVE - tests/cm5_rehearsal/inside.sh
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# Runs as root inside the stand-in of the compute module: "inside.sh install", after a restart "inside.sh rebooted" and
# last "inside.sh lifecycle", which ends with SYNWAVE removed.
# Every key, password and certificate is made here for this run and thrown away with the container.
set -euo pipefail
here=/work/tests
node=/opt/node22/bin/node
own=/opt/synwave/node/bin/node
archive="$(echo /opt/node-archive/node-v22.*.tar.xz)"
archive_sha="$(cat /opt/node-archive/sha256)"
syn=https://synwave.test:8471
nex=https://nexuswave.test:18543
synca=/etc/synwave/tls/server.crt
nexca=/opt/nexuswave/etc/tls/server.crt
password="rehearsal-$(cat /etc/machine-id)"
services="synwave-server synwave-web synwave-analyzer nexuswave-server nexuswave-web nexuswave-maintenance neighbours"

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
  for address in 127.0.0.1:8470 127.0.0.1:8472 127.0.0.1:18190 0.0.0.0:8471 0.0.0.0:18543; do
    ss -ltnH | awk '{print $4}' | grep -qx "$address" || die "nothing listens on $address"
  done
  for port in 80 443 1883 8095 8443 18080 18081 18090 18883; do
    ss -ltnpH "sport = :$port" | grep -q python3 || die "port $port left its owner"
  done
}

check_nodes() {
  for unit in synwave-server synwave-web synwave-analyzer nexuswave-server nexuswave-web nexuswave-maintenance; do
    pid="$(systemctl show -p MainPID --value "$unit")"
    case "$unit" in
      synwave-analyzer) expected="$(readlink -f /usr/bin/python3)" ;;
      synwave-*) expected="$(readlink -f "$own")" ;;
      *) expected="$node" ;;
    esac
    is "$(readlink "/proc/$pid/exe")" "$expected" "node of $unit"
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

install_synwave() {
  python3 /work/tools/install_cm5.py --packages "${packages:-/root/synwave}" --public-host synwave.test --public-key "$public" "$@"
}
manage_synwave() { python3 /work/tools/manage_cm5.py "$@"; }
# A restarted service needs a moment to listen.
health_version() { curl -fsS --retry 30 --retry-delay 1 --retry-all-errors --cacert "$synca" "$syn/api/health" | jq -er .version; }

# The analyzer as the server offers it to a signed in person: there, answering and marked as simulated.
syn_analyzer() {
  curl -fsS --cacert "$synca" -H "authorization: Bearer $(syn_login)" "$syn/api/v1/analyzer$1"
}
check_analyzer() {
  for _ in $(seq 1 60); do
    [ "$(syn_analyzer '' | jq -r .data.link)" = ok ] && [ "$(syn_analyzer '' | jq -r .data.reading.state)" = ok ] && break
    sleep 1
  done
  syn_analyzer '' | jq -e '.data.enabled and .data.link == "ok" and .data.reading.simulated == true and (.data.reading.signals | length > 0)' >/dev/null \
    || die "the analyzer is not offered by the server: $(syn_analyzer '')"
  syn_analyzer /spectrum | jq -e '.data.reading.simulated == true and (.data.reading.spectrum.max_hold | length > 0)' >/dev/null \
    || die "no spectrum with max hold"
}
check_analyzer_switch() {
  step "the analyzer is switched off, stays off on an upgrade and comes back"
  manage_synwave analyzer off --apply
  is "$(systemctl is-active synwave-analyzer || true)" inactive "analyzer switched off"
  is "$(syn_analyzer '' | jq -r .data.enabled)" false "the server without the analyzer"
  install_synwave --apply --https
  is "$(systemctl is-active synwave-analyzer || true)" inactive "analyzer after an upgrade"
  manage_synwave analyzer on --apply
  all_active
  check_analyzer
  step "the analyzer is switched by the request the server leaves"
  order_analyzer false inactive
  order_analyzer true active
  all_active
  check_analyzer
}
# The request as the server writes it, done by synwave-control.path on the real service manager.
order_analyzer() {
  local folder=/var/lib/synwave/control report=/var/lib/synwave-control/report.json
  install -d -o "$(stat -c %u /var/lib/synwave/data)" -g "$(stat -c %g /var/lib/synwave/data)" -m 0700 "$folder"
  rm -f "$report"
  printf '{"on": %s}' "$1" > "$folder/analyzer.json"
  for _ in $(seq 1 90); do [ -f "$report" ] && break; sleep 1; done
  [ -f "$report" ] || die "the request was not done: $(journalctl -u synwave-control -n 20 --no-pager)"
  jq -e ".ok == true and .on == $1" "$report" >/dev/null || die "the request failed: $(journalctl -u synwave-control -n 20 --no-pager)"
  is "$(systemctl is-active synwave-analyzer || true)" "$2" "analyzer after the order"
}

# The fingerprint a screen is paired with: read without root, equal to the one of the certificate, joined in one line.
shown_fingerprint() {
  runuser -u nobody -- python3 /work/tools/manage_cm5.py fingerprint > /tmp/fingerprint.log
  grep -q 'the one synwave-web presents now' /tmp/fingerprint.log || die "the fingerprint was not compared with the running service"
  sed -n 's/^\[synwave\]   //p' /tmp/fingerprint.log | paste -s -d :
}
check_fingerprint() {
  is "$(shown_fingerprint)" "$(openssl x509 -in "$synca" -noout -fingerprint -sha256 | cut -d = -f 2)" "fingerprint of the certificate"
  [ ! -s /root/fingerprint ] || is "$(shown_fingerprint)" "$(cat /root/fingerprint)" "fingerprint kept"
}

# What the server puts in the QR that pairs an app: the certificate and the port of the HTTPS front.
check_pairing() {
  local found
  found="$(curl -fsS --retry 30 --retry-delay 1 --retry-all-errors --cacert "$synca" -H "authorization: Bearer $(syn_login)" "$syn/api/pairing/settings")"
  is "$(jq -r '.data.cert_fingerprint' <<< "$found")" "$(shown_fingerprint | tr -d ':' | tr 'A-F' 'a-f')" "fingerprint in the pairing QR"
  is "$(jq -r '.data.public_port' <<< "$found")" 8471 "port in the pairing QR"
  is "$(jq -r '.data.pairing, .data.discovery' <<< "$found" | paste -s -d ' ')" "false true" "pairing and discovery as they come"
}

radio_units="synwave-fm synwave-broadcastd synwave-supervisor"
radio() { python3 /work/tools/radio_cm5.py "$@"; }
# The services of BROADCAST and CONTROL run, are enabled and did not have to be started again; the server reads them.
radio_active() {
  for unit in $radio_units; do
    is "$(systemctl is-enabled "$unit" || true)" enabled "$unit enabled"
    is "$(systemctl is-active "$unit" || true)" active "$unit active"
    is "$(systemctl show -p NRestarts --value "$unit")" 0 "restarts of $unit"
  done
  [ -S /run/synwave-supervisor/supervisor.sock ] || die "the supervisor has no socket"
  local session found
  session="$(syn_login)"
  for _ in $(seq 1 30); do
    found="$(curl -fsS --cacert "$synca" -H "authorization: Bearer $session" "$syn/api/broadcast")"
    jq -e '.data.link == "ok" and .data.supervision.link == "ok"' <<< "$found" > /dev/null && break
    sleep 1
  done
  jq -e '.data.link == "ok" and .data.supervision.link == "ok"' <<< "$found" > /dev/null || die "the server does not read BROADCAST: $found"
  is "$(status --cacert "$synca" -H "authorization: Bearer $session" "$syn/api/v1/telemetry")" 200 "telemetry with the supervisor"
}

# An upgrade that does not answer, one that does, the way back, the backup of the state and the uninstall.
check_lifecycle() {
  public="$(cat /root/public)"
  old="$(health_version)"

  step "an upgrade whose server stops at once is undone"
  if packages=/root/broken install_synwave --apply --https; then die "a broken upgrade was accepted"; fi
  is "$(health_version)" "$old" "version after a failed upgrade"
  all_active
  check_sessions
  check_fingerprint
  # The state is behind the link of the dynamic user: the copy taken before the upgrade must hold it.
  [ -L /var/lib/synwave ] || die "/var/lib/synwave is not the link this check is for"
  [ -s /var/lib/synwave-update/data-before-upgrade/users.json ] || die "the copy of the state before the upgrade is empty"

  step "an upgrade, then the way back"
  packages=/root/next install_synwave --apply --https
  [ "$(health_version)" != "$old" ] || die "the upgrade did not change the version"
  manage_synwave rollback --apply
  is "$(health_version)" "$old" "version after rollback"
  check_sessions
  check_fingerprint

  check_analyzer_switch

  step "backup of settings and state, loss, restore"
  systemctl stop synwave-server
  python3 /packages/synwave/backup_machine.py create /root/synwave-all.tgz --data
  rm /var/lib/synwave/data/users.json
  python3 /packages/synwave/backup_machine.py restore /root/synwave-all.tgz --apply
  systemctl start synwave-server
  all_active
  check_sessions

  step "uninstall leaves the other software and, unless asked, the data"
  manage_synwave uninstall --apply
  [ ! -e /opt/synwave ] || die "/opt/synwave is still there"
  is "$(find /etc/systemd/system -name 'synwave-*' | wc -l)" 0 "units left"
  for port in 8470 8471 8472; do ! ss -ltnH "sport = :$port" | grep -q . || die "port $port still listens"; done
  for unit in nexuswave-server nexuswave-web nexuswave-maintenance neighbours; do
    systemctl is-active --quiet "$unit" || die "$unit stopped with the uninstall of SYNWAVE"
  done
  [ -f /etc/synwave/security.json ] && [ -f /var/lib/synwave/data/users.json ] || die "data was removed without --purge"
  install_synwave --apply --https --https-bind 0.0.0.0 --node-archive "$archive" --node-sha256 "$archive_sha" --start-analyzer
  all_active
  check_sessions
  check_fingerprint
  manage_synwave uninstall --purge --apply
  for path in /opt/synwave /etc/synwave /var/lib/synwave /var/lib/private/synwave /var/lib/synwave-update; do
    [ ! -e "$path" ] || die "$path is still there after --purge"
  done
  is "$(curl -s -o /dev/null -w '%{http_code}' --cacert "$nexca" "$nex/healthz")" 200 "NEXUSWAVE after the purge of SYNWAVE"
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
  check_analyzer
  radio_active
  [ "$(kept)" = "$(cat /root/kept)" ] || die "settings or certificates changed"
  check_fingerprint
  echo "REHEARSAL=PASS (after restart)"
  exit 0
fi

if [ "${1:-}" = lifecycle ]; then
  check_lifecycle
  echo "REHEARSAL=PASS (upgrade, rollback, backup, uninstall)"
  exit 0
fi

step "the machine"
cat /etc/os-release | head -n 3; uname -m; /usr/bin/node -v; "$node" -v; systemctl --version | head -n 1
systemctl is-active --quiet neighbours || die "the stand-in of the other software is not running"

step "SYNWAVE packages signed with a key of this run"
openssl genpkey -algorithm ed25519 -out /root/rehearsal-key.pem
cp /packages/synwave/*.tgz /packages/synwave/*.whl /root/
mkdir -p /root/radio && mv /root/synwave-broadcast-*.tgz /root/synwave-control-*.tgz /root/radio/
mkdir -p /root/synwave && mv /root/synwave-*.tgz /root/synwave_analyzer-*.whl /root/synwave/
public="$("$node" /packages/synwave/sign_package.mjs --key /root/rehearsal-key.pem /root/synwave/*.tgz /root/synwave/*.whl | sed -n 's/^public key: //p')"
echo "$public" > /root/public

# Two newer server packages for later: one that stops at once and one that only carries another version number.
server="$(echo /root/synwave/synwave-server-*.tgz)"
current="$(basename "$server" .tgz)"
current="${current#synwave-server-}"
newer="${current%.*}.$((${current##*.} + 1))"
for kind in broken next; do
  mkdir -p "/root/$kind" /tmp/repack
  cp /root/synwave/synwave-studio-* "/root/$kind/"
  tar -xzf "$server" -C /tmp/repack
  jq --arg v "$newer" '.version = $v' /tmp/repack/package.json > /tmp/repack/package.new
  mv /tmp/repack/package.new /tmp/repack/package.json
  if [ "$kind" = broken ]; then
    echo 'process.exit(1);' > /tmp/repack/dist/server.mjs
  else
    sed -i "s/\"${current//./\\.}\"/\"$newer\"/g" /tmp/repack/dist/server.mjs
    grep -qF "\"$newer\"" /tmp/repack/dist/server.mjs || die "the version is not where it was expected in server.mjs"
  fi
  tar -czf "/root/$kind/synwave-server-$newer.tgz" -C /tmp/repack dist package.json package-lock.json LICENSE
  "$node" /packages/synwave/sign_package.mjs --key /root/rehearsal-key.pem "/root/$kind/synwave-server-$newer.tgz" > /dev/null
  rm -rf /tmp/repack
done
# BROADCAST and CONTROL, signed, and two newer versions of BROADCAST: one whose service stops at once and one that runs.
"$node" /packages/synwave/sign_package.mjs --key /root/rehearsal-key.pem /root/radio/*.tgz > /dev/null
first="$(echo /root/radio/synwave-broadcast-*.tgz)"
current="$(basename "$first" .tgz)"
current="${current#synwave-broadcast-}"
newer="${current%.*}.$((${current##*.} + 1))"
for kind in broken next; do
  mkdir -p "/root/radio-$kind" /tmp/repack
  tar -xzf "$first" -C /tmp/repack
  echo "$newer" > /tmp/repack/VERSION
  [ "$kind" != broken ] || cp /bin/false /tmp/repack/synwave-broadcastd
  (cd /tmp/repack && tar -czf "/root/radio-$kind/synwave-broadcast-$newer.tgz" -- *)
  "$node" /packages/synwave/sign_package.mjs --key /root/rehearsal-key.pem "/root/radio-$kind/synwave-broadcast-$newer.tgz" > /dev/null
  rm -rf /tmp/repack
done
for package in /root/nexuswave-*.tgz; do
  "$node" /packages/nexuswave/sign_package.mjs --key /root/rehearsal-key.pem "$package" > /dev/null
done
rm /root/rehearsal-key.pem
# An installer that changes something only with --apply gets it, except when it is asked for a plan.
install_nexuswave() {
  local mode=()
  if grep -qF -- '--apply)' /packages/nexuswave/deploy/install.sh && [[ " $* " != *" --plan "* ]]; then mode=(--apply); fi
  bash /packages/nexuswave/deploy/install.sh ${mode[@]+"${mode[@]}"} "$@"
}
nexargs=(--public-key "$public" --server "$(ls /root/nexuswave-server-*.tgz)" --studio "$(ls /root/nexuswave-studio-*.tgz)")

step "without --node the old Node.js of the system is refused"
if install_synwave --apply; then die "SYNWAVE accepted Node.js 20"; fi
if install_nexuswave "${nexargs[@]}"; then die "NEXUSWAVE accepted Node.js 20"; fi
[ ! -e /opt/synwave ] && [ ! -e /opt/nexuswave ] || die "a refused installation wrote something"

step "ports of other software are refused"
if install_synwave --node "$node" --https-port 18543 --apply; then die "SYNWAVE took a port of NEXUSWAVE"; fi
if install_nexuswave --node "$node" --https-port 8471 "${nexargs[@]}"; then die "NEXUSWAVE took a port of SYNWAVE"; fi

step "SYNWAVE: plan, install with a Node.js of its own on this computer only, then open HTTPS to the network"
python3 /work/tools/manage_cm5.py verify --packages /root/synwave --public-key "$public"
install_synwave --node-archive "$archive" --node-sha256 "$archive_sha" --plan --https
[ ! -e /opt/synwave ] || die "a plan wrote something"
install_synwave --node-archive "$archive" --node-sha256 "$archive_sha" --apply --start --start-analyzer | tee /root/syn1.log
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
check_analyzer
check_fingerprint
check_pairing
shown_fingerprint > /root/fingerprint

step "a second run of both installers keeps settings, certificates and accounts"
kept > /root/kept
install_synwave --apply --https
install_nexuswave "${nexargs[@]}"
[ "$(kept)" = "$(cat /root/kept)" ] || die "a second run changed settings or certificates"
all_active
check_ports
check_nodes
check_sessions
check_fingerprint

step "BROADCAST and CONTROL: services on, a broken update undone, the way back, off stays off"
radio install --packages /root/radio --public-key "$public"
[ ! -e /etc/systemd/system/synwave-fm.service ] || die "a plan wrote something"
radio install --packages /root/radio --public-key "$public" --apply
radio_active
if radio install --packages /root/radio-broken --public-key "$public" --apply; then die "a broken update was accepted"; fi
radio_active
is "$(jq -r .broadcast.version /var/lib/synwave-update/radio.json)" "$current" "BROADCAST after a failed update"
radio install --packages /root/radio-next --public-key "$public" --apply
radio_active
radio rollback --apply
radio_active
is "$(jq -r .broadcast.version /var/lib/synwave-update/radio.json)" "$current" "BROADCAST after the way back"
manage_synwave broadcastd off --apply
radio install --packages /root/radio-next --public-key "$public" --apply
is "$(systemctl is-active synwave-broadcastd || true)" inactive "synwave-broadcastd stays off"
manage_synwave broadcastd on --apply
for _ in $(seq 1 30); do [ -s /var/lib/synwave-air/broadcast_status.json ] && break; sleep 1; done
radio_active
all_active
check_sessions
# The settings of these parts are kept from here on too.
kept > /root/kept

step "journal"
journalctl -u synwave-server -u synwave-web -u nexuswave-server -u nexuswave-web -u nexuswave-maintenance --no-pager | tail -n 40
echo "REHEARSAL=PASS (installation)"
