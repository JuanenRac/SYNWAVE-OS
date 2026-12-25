#!/usr/bin/env bash
# SYNWAVE - tests/release_rehearsal/guide.sh
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# Follows, step by step, the way a person brings both ecosystems to one compute module with the published releases, as a
# normal user with sudo: "guide.sh clean" on an empty machine, "guide.sh upgrade" over the releases before, and then
# "guide.sh after clean|upgrade" once the machine was restarted. Every step is tried even when an earlier one failed.
set -uo pipefail
node=/opt/node22/bin/node
home=/home/hydra-umc
password="rehearsal-$(cat /etc/machine-id)"
for _ in $(seq 1 60); do
  case "$(systemctl is-system-running 2>/dev/null || true)" in running | degraded) break ;; esac
  sleep 1
done
ip_address="$(hostname -I | awk '{print $1}')"
syn="https://$ip_address:8471"
nex="https://$ip_address:18543"
synca=/etc/synwave/tls/server.crt
nexca=/opt/nexuswave/etc/tls/server.crt
failures=()

t() { # name of the step, function
  printf '\n=== %s\n' "$1"
  ( set -e; "$2" )
  local code=$?
  if [ "$code" -ne 0 ]; then failures+=("$1 (exit $code)"); echo "STEP FAILED: $1"; else echo "STEP OK: $1"; fi
}
finish() {
  if [ "${#failures[@]}" -ne 0 ]; then
    printf '\nGUIDE=FAIL (%s)\n' "${#failures[@]}"; printf '  - %s\n' "${failures[@]}"; exit 1
  fi
  printf '\nGUIDE=PASS (%s)\n' "$1"
}
# What the person types, in a shell of their own.
u() { sudo -u hydra-umc -H --preserve-env=GITHUB_TOKEN bash -c "set -e -o pipefail; cd; $1"; }

syn_token() {
  curl -fsS --retry 30 --retry-delay 1 --retry-all-errors --cacert "$synca" -H 'content-type: application/json' \
    -d "{\"user\":\"rehearsal\",\"password\":\"$password\"}" "$syn/api/auth/login" | jq -er .data.token
}
nex_token() {
  curl -fsS --retry 30 --retry-delay 1 --retry-all-errors --cacert "$nexca" -H 'content-type: application/json' \
    -d "{\"name\":\"rehearsal\",\"password\":\"$password\"}" "$nex/api/v1/login" | jq -er .token
}
nex_get() { curl -fsS --cacert "$nexca" -H "authorization: Bearer $(nex_token)" "$nex$1"; }
nex_post() { curl -sS -w '\nHTTP %{http_code}\n' --cacert "$nexca" -H "authorization: Bearer $(nex_token)" -H 'content-type: application/json' -d "$2" "$nex$1"; }

# The one command of the person: the same commands, in the same order.
write_one_command() {
  cat > /tmp/install_wave.sh <<'SCRIPT'
#!/bin/bash
apply="$1"; chain="1"
base="$HOME/wave_install"; mkdir -p "$base"; res=()
sudo -v || { echo "Without sudo nothing is done."; exit 1; }
free=$(df --output=avail -BM / | tail -1 | tr -dc 0-9)
[ "$free" -ge 2048 ] || { echo "Only ${free} MB free; 2 GB are needed."; exit 1; }
if [ -n "$apply" ]; then
  sudo apt-get update || echo "WARNING: apt update failed."
  sudo apt-get install -y git python3 openssl python3-numpy g++ || echo "WARNING: apt failed."
  [ -n "$chain" ] && { sudo apt-get install -y --no-upgrade mosquitto mosquitto-clients || echo "WARNING: apt failed for mosquitto."; }
fi
fetch() { sudo rm -rf "$base/$1"; git clone -q --depth 1 "https://github.com/JuanenRac/$1.git" "$base/$1"; }
step() {  # name, repo, script, options...
  name="$1"; repo="$2"; script="$3"; shift 3
  echo; echo "===== $name ====="
  if fetch "$repo" && sudo --preserve-env=GITHUB_TOKEN python3 "$base/$repo/$script" "$@" $apply; then res+=("$name: OK"); else res+=("$name: FAIL"); fi
}
step "SYNWAVE" SYNWAVE-OS tools/update_cm5.py --lan
# SYNWAVE-MUX 0.0.6 installs the stations service without one of its files; a later release brings it.
missing=/opt/synwave/dab/chain_cpu.py
if [ -n "$apply" ] && [ -f /opt/synwave/dab/synwave_chain.py ] && [ ! -f "$missing" ]; then
  source="$(sudo find /var/cache/synwave-install -path '*SYNWAVE-MUX*/tools/chain_cpu.py' | sort -V | tail -1)"
  if [ -n "$source" ] && sudo install -m 644 "$source" "$missing" && sudo systemctl restart synwave-stations; then res+=("DAB CHAIN FILE: OK"); else res+=("DAB CHAIN FILE: FAIL"); fi
fi
step "NEXUSWAVE" NEXUSWAVE-SERVER deploy/update.py --lan
[ -n "$chain" ] && step "SIMULATED FM CHAIN" NEXUSWAVE-NODE-IP-MPX deploy/install_chain.py
if [ -n "$chain" ]; then
  echo; echo "===== CHAIN TO STUDIO LINK ====="
  if sudo python3 "$base/NEXUSWAVE-NODE-IP-MPX/deploy/install_chain.py" --link-studio $apply; then res+=("LINK: OK"); else res+=("LINK: FAIL"); fi
fi
echo; echo "===== SUMMARY ====="; printf '%s\n' "${res[@]}"
for s in synwave-server synwave-web synwave-analyzer synwave-stations nexuswave-server nexuswave-web nexuswave-chain nexuswave-broker; do
  printf '%-20s %s\n' "$s" "$(systemctl is-active "$s" 2>/dev/null)"
done
! printf '%s\n' "${res[@]}" | grep -q FAIL
SCRIPT
  chmod 644 /tmp/install_wave.sh
}

prepare_user() {
  apt-get update -qq
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq sudo git > /dev/null
  id hydra-umc > /dev/null 2>&1 || useradd -m -s /bin/bash hydra-umc
  printf 'hydra-umc ALL=(ALL) NOPASSWD: ALL\nDefaults env_keep += "GITHUB_TOKEN"\n' > /etc/sudoers.d/rehearsal
  chmod 440 /etc/sudoers.d/rehearsal
  write_one_command
}

# ------------------------------------------------------------- what was on the machine before
previous_synwave() {
  openssl genpkey -algorithm ed25519 -out /root/key.pem
  mkdir -p /root/older
  cp /older/prev/packages/*.tgz /root/older/
  public="$("$node" /older/sign_package.mjs --key /root/key.pem /root/older/*.tgz | sed -n 's/^public key: //p')"
  rm /root/key.pem
  python3 /older/prev/os/tools/install_cm5.py --packages /root/older --public-host "$ip_address" --public-key "$public" --apply --https \
    --https-bind 0.0.0.0 --node-archive "$(echo /opt/node-archive/node-v22.*.tar.xz)" --node-sha256 "$(cat /opt/node-archive/sha256)"
  curl -fsS --retry 30 --retry-delay 1 --retry-all-errors --cacert "$synca" -H "authorization: Bearer $(cat /etc/synwave/first-admin-token)" \
    -H 'content-type: application/json' -d "{\"name\":\"rehearsal\",\"role\":\"administrator\",\"password\":\"$password\"}" "$syn/api/admin/users"
  rm /etc/synwave/first-admin-token
}
previous_nexuswave() {
  mkdir -p /root/nexolder
  cp /older/nexus-prev/packages/*.tgz /root/nexolder/
  public="$("$node" /older/nexus-prev/sign_package.mjs --new-key /root/nexkey.pem | cut -d = -f 2)"
  for package in /root/nexolder/*.tgz; do "$node" /older/nexus-prev/sign_package.mjs --key /root/nexkey.pem "$package" > /dev/null; done
  rm /root/nexkey.pem
  bash /older/nexus-prev/deploy/install.sh --apply --lan --node "$node" --public-key "$public" \
    --server "$(echo /root/nexolder/nexuswave-server-*.tgz)" --studio "$(echo /root/nexolder/nexuswave-studio-*.tgz)"
  sed -i '/^NEXUSWAVE_UPDATE_PUBLIC_KEY=/d' /opt/nexuswave/etc/maintenance.env
  curl -fsS --retry 30 --retry-delay 1 --retry-all-errors --cacert "$nexca" \
    -H "authorization: Bearer $(sed -n 's/^NEXUSWAVE_ADMIN_TOKEN=//p' /opt/nexuswave/etc/server.env)" -H 'content-type: application/json' \
    -d "{\"name\":\"rehearsal\",\"role\":\"admin\",\"password\":\"$password\"}" "$nex/api/v1/users"
}
previous_chain_and_stations() {
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq g++ mosquitto mosquitto-clients > /dev/null || true
  u 'mkdir -p wave_install && git clone -q --depth 1 --branch v0.0.6 https://github.com/JuanenRac/SYNWAVE-MUX.git && sudo sh SYNWAVE-MUX/tools/install_stations.sh'
  u 'git clone -q --depth 1 --branch v0.0.5 https://github.com/JuanenRac/NEXUSWAVE-NODE-IP-MPX.git wave_install/NEXUSWAVE-NODE-IP-MPX
     sudo python3 wave_install/NEXUSWAVE-NODE-IP-MPX/deploy/install_chain.py --apply
     sudo python3 wave_install/NEXUSWAVE-NODE-IP-MPX/deploy/install_chain.py --link-studio --apply'
}

# ------------------------------------------------------------- the guide
plan_only() { u 'bash /tmp/install_wave.sh ""'; [ ! -e /opt/synwave ] && [ ! -e /opt/nexuswave ]; }
one_command() { u 'bash /tmp/install_wave.sh --apply'; }

ports() {
  ss -ltnup
  local listening
  listening="$(ss -ltnH | awk '{print $4}')"
  for address in 0.0.0.0:8471 127.0.0.1:8470 127.0.0.1:8472 127.0.0.1:8480 127.0.0.1:9100 127.0.0.1:9101 0.0.0.0:18543 127.0.0.1:18190 127.0.0.1:18885; do
    echo "$listening" | grep -qx "$address" || { echo "nothing listens on $address"; return 1; }
  done
  for address in 18544 18195; do
    if echo "$listening" | grep -q ":$address\$"; then echo "$address is on although off from the factory"; return 1; fi
  done
}

first_users() {
  if u 'sudo test -e /etc/synwave/first-admin-token'; then
    token="$(u 'sudo cat /etc/synwave/first-admin-token')"
    curl -fsS --cacert "$synca" -H "authorization: Bearer $token" -H 'content-type: application/json' \
      -d "{\"name\":\"rehearsal\",\"role\":\"administrator\",\"password\":\"$password\"}" "$syn/api/admin/users"
    u 'sudo rm /etc/synwave/first-admin-token'
  fi
  syn_token > /dev/null
  if ! nex_token > /dev/null 2>&1; then
    line="$(u 'sudo grep ADMIN_TOKEN /opt/nexuswave/etc/server.env')"
    curl -fsS --cacert "$nexca" -H "authorization: Bearer ${line#*=}" -H 'content-type: application/json' \
      -d "{\"name\":\"rehearsal\",\"role\":\"admin\",\"password\":\"$password\"}" "$nex/api/v1/users"
    nex_token > /dev/null
  fi
  curl -fsS --cacert "$synca" "$syn/" | grep -qi '<!doctype html>'
  curl -fsS --cacert "$nexca" "$nex/" | grep -qi '<!doctype html>'
}

synwave_readings() {
  token="$(syn_token)"
  for path in telemetry alarms system analyzer transmitter/level-ceiling; do
    printf '%s: ' "$path"
    curl -sS -o /tmp/answer -w '%{http_code} ' --cacert "$synca" -H "authorization: Bearer $token" "$syn/api/v1/$path"
    head -c 300 /tmp/answer; echo
    curl -fsS -o /dev/null --cacert "$synca" -H "authorization: Bearer $token" "$syn/api/v1/$path"
  done
  printf 'stations through the server: '
  curl -sS -w ' HTTP %{http_code}\n' --cacert "$synca" -H "authorization: Bearer $token" "$syn/api/stations/status" | tail -c 400
}

chain_readings() {
  u 'sudo systemctl start nexuswave-chain'
  for _ in $(seq 1 40); do
    nex_get /api/v1/nodes | jq -e '.nodes[] | select(.node_id == "ip-mpx-sim")' > /dev/null && break
    sleep 1
  done
  nex_get /api/v1/nodes | jq -c .
  nex_get /api/v1/nodes | jq -e '.nodes[] | select(.node_id == "ip-mpx-sim")' > /dev/null
  sleep 12
  nex_get '/api/v1/chain?detail=meters' | jq -c .
  nex_get '/api/v1/chain?detail=meters' | grep -q dbfs
  journalctl -u nexuswave-chain -n 8 --no-pager -o cat
  journalctl -u nexuswave-chain -o cat --no-pager | grep -q SIMULATED
}

multiplex_files() {
  u 'sudo ls -l /var/lib/synwave-stations/chain/'
  before="$(u 'sudo stat -c %s /var/lib/synwave-stations/chain/out.eti /var/lib/synwave-stations/chain/out.edi | paste -s -d " "')"
  sleep 5
  after="$(u 'sudo stat -c %s /var/lib/synwave-stations/chain/out.eti /var/lib/synwave-stations/chain/out.edi | paste -s -d " "')"
  echo "eti and edi: $before -> $after"
  [ "$before" != "$after" ]
}

receiver() {
  u 'sudo apt-get install -y -qq netcat-openbsd libfaad2 python3-numpy > /dev/null'
  u 'git clone -q --depth 1 https://github.com/JuanenRac/SYNWAVE-TOOLS.git
     cd SYNWAVE-TOOLS
     timeout 20 nc 127.0.0.1 9100 > /tmp/synwave.edi || true
     ls -l /tmp/synwave.edi
     PYTHONPATH=src python3 -m synwave_tools.receiver /tmp/synwave.edi --list | tee ~/services.txt'
  local name
  # The name as the receiver lists it: the label of the multiplex, which is shorter than the name of the station.
  name="$(sed -n 's/^  [0-9A-F]*  \(.*[^ ]\)  *sub-channel .*/\1/p' $home/services.txt | head -n 1)"
  [ -n "$name" ]
  echo "decoding: $name"
  u "cd SYNWAVE-TOOLS && PYTHONPATH=src python3 -m synwave_tools.receiver /tmp/synwave.edi --service \"$name\" --wav /tmp/synwave.wav; ls -l /tmp/synwave.wav"
  u 'synwave-tools receiver /tmp/synwave.edi --list > /dev/null'
}

load() { u 'top -b -n 1 | head -30'; free -m; u 'command -v vcgencmd || echo "vcgencmd is not on a stand-in"'; }

rds_order() {
  nex_post /api/v1/nodes/ip-mpx-sim/rds '{"settings":"nexuswave-rds=1\npi=C201\nps=PRUEBA\nradiotext=Compute module test\nclock=1\n"}' | tee /tmp/rds
  grep -q 'HTTP 202' /tmp/rds
  sleep 25
  nex_get /api/v1/commands | jq -c '.commands[0]'
  nex_get /api/v1/commands | jq -c '.commands[0]' | grep -q '"done"'
  journalctl -u nexuswave-chain -o cat --no-pager | grep 'SIMULATED rds pi=C201' | tail -n 2 | grep .
}

transmitter_node() {
  cp /work/tests/release_rehearsal/tx_node_sim.py $home/nexuswave_tx_node_sim.py
  chmod 644 $home/nexuswave_tx_node_sim.py
  u 'sudo apt-get install -y -qq mosquitto-clients > /dev/null'
  # The person types the password twice; -b stands for that.
  u 'sudo mosquitto_passwd -b /etc/nexuswave-chain/broker.passwd tx-sim rehearsal-only'
  u 'sudo chown root:mosquitto /etc/nexuswave-chain/broker.passwd && sudo chmod 640 /etc/nexuswave-chain/broker.passwd'
  u "printf '\nuser tx-sim\ntopic readwrite nexuswave/tx-sim/#\n' | sudo tee -a /etc/nexuswave-chain/broker.acl >/dev/null"
  u 'sudo systemctl restart nexuswave-broker'
  rm -f /tmp/tx.in; mkfifo /tmp/tx.in; chmod 644 /tmp/tx.in
  sudo -u hydra-umc -H bash -c 'cd; NEXUSWAVE_SIM_MQTT_PASSWORD=rehearsal-only exec python3 -u nexuswave_tx_node_sim.py --port 18885 --user tx-sim --node tx-sim --power-control --max-w 300 < /tmp/tx.in > /tmp/tx.log 2>&1' &
  local sim=$!
  exec 7> /tmp/tx.in
  local good=0
  for _ in $(seq 1 40); do
    nex_get /api/v1/nodes | jq -e '.nodes[] | select(.node_id == "tx-sim")' > /dev/null && { good=1; break; }
    sleep 1
  done
  if [ "$good" = 1 ]; then
    nex_get /api/v1/nodes | jq -c '.nodes[] | select(.node_id == "tx-sim")'
    nex_post /api/v1/nodes/tx-sim/power '{"power_w":50}'
    sleep 5
    nex_get /api/v1/commands | jq -c '.commands[0]'
    nex_get /api/v1/commands | jq -c '.commands[0]' | grep -q '"done"' || good=0
    echo interlock >&7; echo silence >&7; sleep 6
    nex_get /api/v1/alarms | head -c 600; echo
    echo sound >&7; echo normal >&7; sleep 3
  fi
  echo quit >&7; exec 7>&-
  wait "$sim" || true
  cat /tmp/tx.log
  [ "$good" = 1 ]
}

remove_node_account() {
  u 'sudo python3 ~/wave_install/NEXUSWAVE-NODE-IP-MPX/deploy/install_chain.py --link-studio --apply'
  if grep -q '^tx-sim:' /etc/nexuswave-chain/broker.passwd; then echo "the account is still there"; return 1; fi
}

monitoring_page() {
  code=0
  u 'sudo --preserve-env=GITHUB_TOKEN python3 ~/wave_install/NEXUSWAVE-SERVER/deploy/update.py --monitoring-web --apply' | tee /tmp/monitoring || code=$?
  cat /tmp/monitoring
  if [ -d /opt/nexuswave/monitoring/current ]; then [ "$code" = 0 ]; else grep -q "not signed" /tmp/monitoring && [ "$code" != 0 ]; fi
  u 'sudo --preserve-env=GITHUB_TOKEN python3 ~/wave_install/NEXUSWAVE-SERVER/deploy/update.py --no-monitoring-web --apply'
}

second_run() {
  u 'sudo systemctl stop nexuswave-chain'
  # The report the updater suggests leaves files of root in the folder that the command clears.
  u 'sudo python3 ~/wave_install/SYNWAVE-OS/tools/diagnose_cm5.py > /dev/null'
  one_command
  syn_token > /dev/null
  nex_token > /dev/null
}

versions_and_pairing() {
  grep . /opt/synwave/dab-tools/VERSION /opt/synwave/encoder/VERSION
  cat /var/lib/synwave-update/installed.json; echo
  ls -l /opt/nexuswave/server/current /opt/nexuswave/studio/current /opt/synwave/dab/chain_cpu.py
  local admin shown real
  admin="$(nex_token)"
  curl -fsS --cacert "$nexca" -H "authorization: Bearer $admin" "$nex/api/v1/pairing-settings" | tee /tmp/pairing; echo
  shown="$(tr -d ':' < /tmp/pairing | tr 'A-F' 'a-f')"
  real="$(openssl x509 -in "$nexca" -noout -fingerprint -sha256 | cut -d = -f 2 | tr -d ':' | tr 'A-F' 'a-f')"
  echo "certificate: $real"
  echo "$shown" | grep -q "$real"
  curl -fsS --cacert "$nexca" -X PUT -H "authorization: Bearer $admin" -H 'content-type: application/json' -d '{"pairing":true}' "$nex/api/v1/pairing-settings"; echo
  curl -fsS --cacert "$nexca" -X POST -H "authorization: Bearer $admin" -H 'content-type: application/json' -d "{\"origin\":\"$nex\"}" "$nex/api/v1/pairing/code"; echo
  curl -fsS --cacert "$nexca" -X PUT -H "authorization: Bearer $admin" -H 'content-type: application/json' -d '{"pairing":false}' "$nex/api/v1/pairing-settings"; echo
}
check_synwave() { u 'python3 ~/wave_install/SYNWAVE-OS/tools/update_cm5.py --check'; }
check_nexuswave() { u 'sudo python3 ~/wave_install/NEXUSWAVE-SERVER/deploy/update.py --check'; }
accounts_after_restart() {
  syn_token > /dev/null
  nex_token > /dev/null
  for unit in synwave-server synwave-web synwave-analyzer synwave-stations nexuswave-server nexuswave-web nexuswave-broker; do
    printf '%-20s %s\n' "$unit" "$(systemctl is-active "$unit" || true)"
    systemctl is-active --quiet "$unit"
  done
  [ "$(systemctl is-active nexuswave-chain || true)" != active ]
  [ "$(systemctl --failed --no-legend | grep -c -v mosquitto.service)" = 0 ]
}
back_synwave() { u 'sudo --preserve-env=GITHUB_TOKEN python3 ~/wave_install/SYNWAVE-OS/tools/update_cm5.py --rollback --apply'; syn_token > /dev/null; }
back_nexuswave() { u 'sudo --preserve-env=GITHUB_TOKEN python3 ~/wave_install/NEXUSWAVE-SERVER/deploy/update.py --rollback --apply'; nex_token > /dev/null; }
forward_again() { write_one_command; one_command; syn_token > /dev/null; nex_token > /dev/null; }
diagnosis() {
  u 'rm -f synwave_diagnostico.txt; d=$(mktemp -d) && git clone -q --depth 1 https://github.com/JuanenRac/SYNWAVE-OS.git $d && sudo python3 $d/tools/diagnose_cm5.py | tee synwave_diagnostico.txt; sudo rm -rf $d'
  grep -q '^== end' $home/synwave_diagnostico.txt
}

case "${1:-}" in
  clean | upgrade)
    prepare_user
    if [ "$1" = upgrade ]; then
      t "before: SYNWAVE of the release before" previous_synwave
      t "before: NEXUSWAVE of the release before" previous_nexuswave
      t "before: DAB+ stations and FM chain of the release before" previous_chain_and_stations
    else
      t "plan only changes nothing" plan_only
    fi
    t "1 one command" one_command
    t "2 ports" ports
    t "versions installed and fingerprint of the pairing QR" versions_and_pairing
    t "3 first users" first_users
    t "4 SYNWAVE readings" synwave_readings
    t "4 FM chain readings" chain_readings
    t "5 ETI and EDI grow" multiplex_files
    t "5 software receiver" receiver
    t "5 load" load
    t "6 RDS order" rds_order
    t "7 simulated transmitter node" transmitter_node
    t "7 the node account is removed" remove_node_account
    t "8 monitoring page" monitoring_page
    t "1 the same command again" second_run
    finish "$1" ;;
  after)
    t "9 after a restart: SYNWAVE check" check_synwave
    t "9 after a restart: NEXUSWAVE check" check_nexuswave
    t "9 after a restart: services and accounts" accounts_after_restart
    t "9 after a restart: ETI and EDI grow" multiplex_files
    if [ "${2:-}" = upgrade ]; then
      t "9 way back of SYNWAVE" back_synwave
      t "9 way back of NEXUSWAVE" back_nexuswave
      t "9 forward again" forward_again
    fi
    t "9 report of the machine" diagnosis
    finish "after $2" ;;
  *) echo "usage: guide.sh clean|upgrade|after clean|after upgrade" >&2; exit 2 ;;
esac
