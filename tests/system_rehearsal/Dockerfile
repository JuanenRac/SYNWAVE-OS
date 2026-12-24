# SYNWAVE - tests/system_rehearsal/Dockerfile
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# What the rehearsal needs on top of the base image of tools/build_image.sh: curl, jq and the official Node.js 22
# archive. chrony runs with -x, so that the clock of the runner is left alone.
FROM synwave-base:ci
RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends curl jq \
 && rm -rf /var/lib/apt/lists/*
RUN set -eu; cd /tmp; base=https://nodejs.org/dist/latest-v22.x; \
    curl -fsSLO "$base/SHASUMS256.txt"; \
    file="$(sed -n 's/^[0-9a-f]*  \(node-v22\.[0-9.]*-linux-arm64\.tar\.xz\)$/\1/p' SHASUMS256.txt)"; \
    curl -fsSLO "$base/$file"; \
    grep "  $file\$" SHASUMS256.txt | sha256sum -c -; \
    mkdir /opt/node-archive; grep "  $file\$" SHASUMS256.txt | cut -d ' ' -f 1 > /opt/node-archive/sha256; \
    mv "$file" /opt/node-archive/; rm SHASUMS256.txt
RUN sed -i 's/^DAEMON_OPTS=.*/DAEMON_OPTS="-F 1 -x"/' /etc/default/chrony \
 && systemctl mask getty@tty1.service systemd-modules-load.service
STOPSIGNAL SIGRTMIN+3
# systemd leaves the mounts of a container private, and then a service never sees its credentials (LoadCredential=).
CMD ["/bin/sh", "-c", "mount --make-rshared / && exec /sbin/init"]
