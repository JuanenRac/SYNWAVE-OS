#!/usr/bin/env bash
# SYNWAVE - tests/cm5_rehearsal/outside.sh
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# Looks at the stand-in from another machine of its network: HTTPS answers there, the plain HTTP servers do not.
set -euo pipefail
name="$1"
address="$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$name")"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
docker exec "$name" cat /etc/synwave/tls/server.crt > "$work/synwave.crt"
docker exec "$name" cat /opt/nexuswave/etc/tls/server.crt > "$work/nexuswave.crt"
curl -fsS --cacert "$work/synwave.crt" --resolve "synwave.test:8471:$address" https://synwave.test:8471/api/health
echo
curl -fsS --cacert "$work/nexuswave.crt" --resolve "nexuswave.test:18543:$address" https://nexuswave.test:18543/healthz
echo
for port in 8470 18190; do
  if curl -s --max-time 5 -o /dev/null "http://$address:$port/"; then echo "FAILED: port $port answers the network" >&2; exit 1; fi
done
echo "NETWORK=PASS"
