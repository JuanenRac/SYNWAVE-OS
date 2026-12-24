# SYNWAVE - tests/cm5_rehearsal/Dockerfile
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# A stand-in for the compute module: Debian trixie with systemd, the Node.js of the system (as other software of the
# machine would use it), Node.js 22 apart in /opt/node22, the official archive of it in /opt/node-archive (what
# --node-archive takes) and programs already listening on the ports of others.
FROM debian:trixie
RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    ca-certificates curl dbus hostname iproute2 jq nodejs npm openssl procps python3 python3-numpy systemd systemd-sysv xz-utils \
 && rm -rf /var/lib/apt/lists/*
RUN set -eu; cd /tmp; base=https://nodejs.org/dist/latest-v22.x; \
    curl -fsSLO "$base/SHASUMS256.txt"; \
    file="$(sed -n 's/^[0-9a-f]*  \(node-v22\.[0-9.]*-linux-arm64\.tar\.xz\)$/\1/p' SHASUMS256.txt)"; \
    curl -fsSLO "$base/$file"; \
    grep "  $file\$" SHASUMS256.txt | sha256sum -c -; \
    mkdir /opt/node22; tar -xJf "$file" -C /opt/node22 --strip-components=1 --no-same-owner; \
    mkdir /opt/node-archive; grep "  $file\$" SHASUMS256.txt | cut -d ' ' -f 1 > /opt/node-archive/sha256; \
    mv "$file" /opt/node-archive/; rm SHASUMS256.txt
COPY neighbours.py /opt/neighbours.py
COPY neighbours.service /etc/systemd/system/neighbours.service
# A console and kernel modules are the host's business: without this the container reports them as failed.
RUN systemctl enable neighbours.service && systemctl mask getty@tty1.service systemd-modules-load.service
STOPSIGNAL SIGRTMIN+3
# systemd leaves the mounts of a container private, and then a service never sees its credentials (LoadCredential=).
# On a real machine it shares them at boot.
CMD ["/bin/sh", "-c", "mount --make-rshared / && exec /sbin/init"]
