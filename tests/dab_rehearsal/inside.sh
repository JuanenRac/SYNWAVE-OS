#!/usr/bin/env bash
# SYNWAVE - tests/dab_rehearsal/inside.sh
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# Runs as root in the stand-in of the compute module: "inside.sh install main|published" or "inside.sh rebooted".
# The steps are those of an installation of both ecosystems on one machine, in the same order.
set -euo pipefail
step() { printf '\n=== %s\n' "$*"; }
die() { echo "FAILED: $*" >&2; exit 1; }
address="$(hostname -I | awk '{print $1}')"
url="https://$address:8471"
for _ in $(seq 1 60); do
  case "$(systemctl is-system-running 2>/dev/null || true)" in running | degraded) break ;; esac
  sleep 1
done

tone() {
  [ -f /root/tone/tone.wav ] || { mkdir -p /root/tone; ffmpeg -loglevel error -f lavfi -i "sine=frequency=1000:sample_rate=48000" \
    -af volume=0.5 -ac 2 -t 1200 /root/tone/tone.wav; }
  systemd-run --quiet --unit rehearsal-tone python3 -m http.server 8999 --bind 127.0.0.1 --directory /root/tone
  for _ in $(seq 1 30); do curl -fsSI http://127.0.0.1:8999/tone.wav > /dev/null 2>&1 && return 0; sleep 1; done
  die "the test stream does not start"
}

received() {
  step "what the multiplexer wrote is received by the software receiver"
  sleep 8
  tail -c $((6144 * 400)) /var/lib/synwave-stations/chain/out.eti > /root/last.eti
  synwave-tools receiver /root/last.eti --list | tee /root/services.txt
  grep -q "TONO CI" /root/services.txt || die "the service is not in the ETI"
  synwave-tools receiver /root/last.eti --service "TONO CI" --wav /root/tono.wav > /dev/null
  python3 - <<'PY'
import array, wave
with wave.open("/root/tono.wav", "rb") as sound:
    frames = sound.getnframes()
    peak = max(map(abs, array.array("h", sound.readframes(frames))), default=0)
print(f"decoded {frames} frames, peak {peak}")
assert frames > 48000 and peak > 1000, "the decoded sound is silence or too short"
PY
  synwave-tools inspector --help > /dev/null
}

status() {
  for unit in synwave-server synwave-web synwave-analyzer synwave-stations nexuswave-server nexuswave-web; do
    state="$(systemctl is-active "$unit" || true)"
    printf '%-20s %s\n' "$unit" "$state"
    [ "$state" = active ] || die "$unit is $state"
  done
  printf '%-20s %s\n' nexuswave-chain "$(systemctl is-active nexuswave-chain || true)"
}

if [ "$1" = rebooted ]; then
  step "after a restart of the machine"
  sleep 10
  status
  python3 /work/tools/update_cm5.py --check
  tone
  python3 /work/tests/dab_rehearsal/operate.py "$url" check
  received
  echo "REHEARSAL=PASS (after the restart)"
  exit 0
fi

mode="$2"
command="python3 /work/tools/update_cm5.py"
step "the packages the installation asks for"
apt-get update -qq
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq git python3 openssl python3-numpy g++ > /dev/null
if [ "$mode" = main ]; then
  openssl genpkey -algorithm ed25519 -out /root/key.pem
  mkdir /root/signed
  cp /main/packages/synwave/synwave-*.tgz /main/packages/synwave/*.whl /root/signed/
  /opt/node22/bin/node /main/packages/synwave/sign_package.mjs --key /root/key.pem /root/signed/*.tgz /root/signed/*.whl \
    | sed -n 's/^public key: //p' > /root/public-key
  rm /root/key.pem
  command="python3 /work/tests/dab_rehearsal/from_main.py"
fi
fetch() { git clone -q --depth 1 "https://github.com/JuanenRac/$1.git" "/root/wave_install/$1"; }
mkdir -p /root/wave_install

step "SYNWAVE"
$command --lan --apply --start-stations --start-analyzer
step "NEXUSWAVE"
fetch NEXUSWAVE-SERVER
python3 /root/wave_install/NEXUSWAVE-SERVER/deploy/update.py --lan --apply
step "simulated FM chain"
fetch NEXUSWAVE-NODE-IP-MPX
python3 /root/wave_install/NEXUSWAVE-NODE-IP-MPX/deploy/install_chain.py --apply
status

step "no radio output, no port of the DAB+ chain open to the network"
ss -ltn | grep -E ':(8470|8472|8480|9100|9101) ' | grep -v '127.0.0.1' && die "a local port listens on the network"
arecord --version > /dev/null || die "alsa-utils is missing"
for program in synwave-encoderd synwave-aacenc; do test -x "/opt/synwave/encoder/$program" || die "$program is missing"; done
if [ "$mode" = main ]; then
  /opt/synwave/dab-tools/synwave-rx --help > /dev/null || die "synwave-rx is missing"
fi

step "a DAB+ multiplex made and changed as from Studio and the screen"
tone
# The test stream is on this computer: the stations service takes such an address only when its settings name it.
grep -q '^private_networks' /etc/synwave/stations.conf || echo 'private_networks = 127.0.0.1' >> /etc/synwave/stations.conf
# The multiplexer writes no files from the factory: the check of what it sends reads the ETI file.
grep -q '^write_eti_file' /etc/synwave/stations.conf || echo 'write_eti_file = on' >> /etc/synwave/stations.conf
systemctl restart synwave-stations
for _ in $(seq 1 30); do curl -s -o /dev/null http://127.0.0.1:8480/ && break; sleep 1; done
python3 /work/tests/dab_rehearsal/operate.py "$url" make
received

if [ "$mode" = main ]; then
  step "the files of the broadcast side and the simulated supervisor, off as installed"
  [ ! -e /etc/systemd/system/synwave-fm.service ] && [ ! -e /etc/systemd/system/synwave-supervisor.service ] || die "switched on"
  python3 /work/tools/manage_cm5.py onair on --program /main/programs/synwave-fm --apply
  python3 /work/tools/manage_cm5.py supervisor on --program /main/programs/synwave-supervisor-sim \
    --limits /main/programs/limits.cfg --reference-limits /main/programs/reference.cfg --require-first-reference --apply
  python3 /work/tests/dab_rehearsal/operate.py "$url" air
  for unit in synwave-fm synwave-supervisor synwave-server; do
    [ "$(systemctl is-active "$unit")" = active ] || die "$unit is not active"
  done
  [ "$(cat /var/lib/synwave-air/warning)" = off ] || die "the server does not write the order of a warning"
  python3 /work/tools/manage_cm5.py supervisor off --apply
  python3 /work/tools/manage_cm5.py onair off --apply
  [ "$(systemctl is-active synwave-server)" = active ] || die "the server did not come back"
fi

step "the same command again keeps the multiplex"
$command --lan --apply
python3 /work/tools/update_cm5.py --check
python3 /work/tests/dab_rehearsal/operate.py "$url" check
systemctl stop rehearsal-tone || true
echo "REHEARSAL=PASS (installation and operation, $mode)"
