#!/usr/bin/env bash
# SYNWAVE - tests/system_rehearsal/run.sh
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# Clean installation on the base image and every optional system setting, on and off, seen from a second machine.
#   run.sh <folder of the packages>     (needs the image synwave-system:ci, built from the Dockerfile beside)
# Every key is made for the run and thrown away with the containers. It is not the board.
set -euo pipefail
packages="$1"
repo="$(cd "$(dirname "$0")/../.." && pwd)"
server=172.31.250.10
step() { printf '\n=== %s\n' "$*"; }
die() { echo "FAILED: $*" >&2; exit 1; }
is() { [ "$1" = "$2" ] || die "$3: got '$1', expected '$2'"; }
on() { docker exec cm "$@"; }
sh_on() { docker exec cm bash -euo pipefail -c "$1"; }
far() { docker exec client "$@"; }
system() { on python3 /work/tools/system_cm5.py "$@"; }

step "two machines"
docker network create --subnet 172.31.250.0/24 lab > /dev/null
docker run --detach --privileged --cgroupns=host --network lab --ip "$server" --name cm --hostname cm \
  --volume /sys/fs/cgroup:/sys/fs/cgroup:rw --tmpfs /run --tmpfs /run/lock --add-host synwave.test:127.0.0.1 \
  --volume "$repo:/work:ro" --volume "$packages:/packages:ro" synwave-system:ci > /dev/null
docker run --detach --privileged --network lab --ip 172.31.250.20 --name client synwave-system:ci sleep infinity > /dev/null

wait_boot() {
  for _ in $(seq 1 60); do
    case "$(on systemctl is-system-running 2>/dev/null || true)" in running | degraded) return ;; esac
    sleep 1
  done
  die "systemd did not finish starting"
}
active() {
  for unit in synwave-server synwave-web; do
    for _ in $(seq 1 60); do on systemctl is-active --quiet "$unit" && break; sleep 1; done
    on systemctl is-active --quiet "$unit" || die "$unit is not active"
  done
  is "$(sh_on 'systemctl --failed --no-legend | wc -l')" 0 "failed units"
}
# Signs in with the account made after the installation: the state of the server is there and readable by it.
signed_in() {
  sh_on 'curl -fsS --retry 20 --retry-delay 1 --retry-all-errors --cacert /etc/synwave/tls/server.crt -H "content-type: application/json" \
    -d "{\"user\":\"rehearsal\",\"password\":\"rehearsal-password-of-this-run\"}" https://synwave.test:8471/api/auth/login | jq -e .data.token > /dev/null'
}
user_of() { sh_on "ps -o user:32= -p \$(systemctl show -p MainPID --value $1) | tr -d ' '"; }
# Does the second machine get an answer?
reaches() { far curl -ks --max-time 5 -o /dev/null "$1"; }
opens() { reaches "$1" || die "$1 does not answer the second machine ($2)"; }
closed() { if reaches "$1"; then die "$1 answers the second machine ($2)"; fi; }

wait_boot
step "clean installation on the base image"
sh_on 'mkdir /root/packages; cp /packages/synwave/*.tgz /root/packages/
  tar -xJf /opt/node-archive/node-v22.*.tar.xz -C /tmp
  openssl genpkey -algorithm ed25519 -out /root/key.pem
  /tmp/node-v22.*/bin/node /packages/synwave/sign_package.mjs --key /root/key.pem /root/packages/*.tgz | sed -n "s/^public key: //p" > /root/public
  rm -r /root/key.pem /tmp/node-v22.*
  python3 /work/tools/install_cm5.py --packages /root/packages --public-host synwave.test --public-key "$(cat /root/public)" \
    --node-archive /opt/node-archive/node-v22.*.tar.xz --node-sha256 "$(cat /opt/node-archive/sha256)" --https --https-bind 0.0.0.0 --apply'
active
is "$(on systemctl show -p Type --value synwave-server)" notify "type of the server unit"
is "$(on systemctl show -p Type --value synwave-web)" notify "type of the web unit"
sh_on 'curl -fsS --cacert /etc/synwave/tls/server.crt -H "authorization: Bearer $(cat /etc/synwave/first-admin-token)" -H "content-type: application/json" \
  -d "{\"name\":\"rehearsal\",\"role\":\"administrator\",\"password\":\"rehearsal-password-of-this-run\"}" https://synwave.test:8471/api/admin/users > /dev/null'
signed_in
opens "https://$server:8471/api/health" "installed"
is "$(system status | grep -c ': off')" 4 "settings off after installing"
is "$(sh_on 'nft list ruleset | grep -c synwave || true')" 0 "firewall rules after installing"
is "$(sh_on 'getent passwd | grep -c ^synwave || true')" 0 "users after installing"

step "watchdog: a server that hangs is started again"
before="$(on systemctl show -p MainPID --value synwave-server)"
on kill -STOP "$before"
for _ in $(seq 1 90); do
  now="$(on systemctl show -p MainPID --value synwave-server)"
  [ "$now" != "$before" ] && [ "$now" != 0 ] && break
  sleep 1
done
[ "$(on systemctl show -p NRestarts --value synwave-server)" -ge 1 ] || die "the hung server was not restarted"
active
signed_in

step "fixed users: on, a second installer run, off, on"
system users on
is "$(sh_on 'getent passwd | grep -c ^synwave || true')" 0 "users after a plan"
system users on --apply
active
signed_in
is "$(user_of synwave-server)" synwave-server "user of the server"
is "$(user_of synwave-web)" synwave-web "user of the web front"
is "$(on stat -c '%F %U %a' /var/lib/synwave)" "directory synwave-server 700" "state folder"
is "$(on stat -c '%U' /var/lib/synwave/data/users.json)" synwave-server "owner of the users file"
sh_on 'python3 /work/tools/install_cm5.py --packages /root/packages --public-host synwave.test --public-key "$(cat /root/public)" --https --apply'
active
signed_in
is "$(user_of synwave-server)" synwave-server "user after a second installer run"
system users off --apply
active
signed_in
is "$(sh_on 'grep -c ^synwave /etc/passwd || true')" 0 "users after switching them off"
on test -L /var/lib/synwave || die "the state did not go back to the dynamic user"
system users on --apply
active
signed_in

step "firewall: rules on trial undo themselves"
system firewall try --allow-from 192.0.2.0/24 --seconds 25 --apply
closed "https://$server:8471/api/health" "rules that leave it out"
sleep 35
opens "https://$server:8471/api/health" "after the trial ran out"
if system firewall confirm --apply; then die "confirmed rules that had run out"; fi

step "firewall: ports of SYNWAVE only, confirmed"
on systemd-run --unit=neighbour python3 -m http.server 9999
sleep 2
system firewall try --allow-from 172.31.250.0/24 --apply
system firewall confirm --apply
opens "https://$server:8471/api/health" "allowed network"
opens "http://$server:9999/" "other software is left alone"
system firewall try --allow-from 192.0.2.0/24 --apply
system firewall confirm --apply
closed "https://$server:8471/api/health" "not the allowed network"
opens "http://$server:9999/" "other software is left alone"
system firewall off --apply
opens "https://$server:8471/api/health" "firewall off"

step "firewall: closed"
if system firewall try --closed --allow-from 172.31.250.0/24 --apply; then die "closed rules without a word about SSH"; fi
system firewall try --closed --no-ssh --allow-from 172.31.250.0/24 --apply
system firewall confirm --apply
opens "https://$server:8471/api/health" "allowed network"
closed "http://$server:9999/" "not listed"
system firewall try --closed --no-ssh --allow-from 172.31.250.0/24 --keep-open 9999/tcp --apply
system firewall confirm --apply
opens "http://$server:9999/" "kept open"

step "VPN"
system vpn on --endpoint "$server" --apply
# The closed firewall has to be told about the port of the VPN. Studio is now closed to the local network.
system firewall try --closed --no-ssh --allow-from 192.0.2.0/24 --apply
system firewall confirm --apply
system vpn add laptop --out /root/laptop.conf --apply
is "$(on stat -c %a /root/laptop.conf)" 600 "mode of the settings of the device"
address="$(sh_on 'sed -n "s|^AllowedIPs = \(.*\)/32\$|\1|p" /root/laptop.conf')"
on cat /root/laptop.conf | docker exec -i client sh -c 'umask 077; mkdir -p /etc/wireguard; cat > /etc/wireguard/laptop.conf'
far wg-quick up laptop
closed "https://$server:8471/api/health" "without the VPN"
opens "https://$address:8471/api/health" "through the VPN"
closed "http://$address:9999/" "another port through the VPN"

step "a restart of the machine keeps what was confirmed"
docker restart cm > /dev/null
sleep 5
wait_boot
active
signed_in
is "$(user_of synwave-server)" synwave-server "user after a restart"
on nft list table inet synwave > /dev/null
closed "https://$server:8471/api/health" "without the VPN, after a restart"
opens "https://$address:8471/api/health" "through the VPN, after a restart"

step "VPN: a removed device is out; off"
system vpn remove laptop --apply
closed "https://$address:8471/api/health" "removed device"
system vpn off --apply
if on ip link show wg-synwave; then die "the VPN interface is still there"; fi

step "time"
system time on --apply
on systemctl is-active --quiet chrony || die "chrony is not running"
sleep 3
on chronyc -N sources -a
[ "$(sh_on 'chronyc -N sources -a | grep -cE "cloudflare|netnod|ptbtime" || true')" -ge 1 ] || die "chrony does not have the added sources"
system time off --apply
on systemctl is-active --quiet chrony || die "chrony is not running"

step "uninstall takes the settings away"
system vpn on --endpoint "$server" --apply
system time on --apply
on python3 /work/tools/manage_cm5.py uninstall --purge --apply
for path in /opt/synwave /etc/synwave /var/lib/synwave /etc/wireguard/wg-synwave.conf /etc/wireguard/synwave-vpn.json /etc/chrony/conf.d/synwave.conf; do
  on test ! -e "$path" || die "$path is still there"
done
is "$(sh_on 'nft list ruleset | grep -c synwave || true')" 0 "rules left"
is "$(sh_on 'find /etc/systemd/system -name "*synwave*" | wc -l')" 0 "units left"
is "$(sh_on 'grep -c ^synwave /etc/passwd || true')" 0 "users left"
echo "REHEARSAL=PASS (system settings)"
