<!-- =============================================================================
SYNWAVE-OS
Copyright (C) JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
GPL-3.0-or-later - see LICENSE
============================================================================= -->

# Installing, upgrading and removing SYNWAVE on a compute module

SYNWAVE-SERVER and SYNWAVE-STUDIO on a Raspberry Pi CM5 with Debian trixie (arm64) that may also run other software. Rehearsed in a container on an arm64 runner; **not yet run on a real machine**. Installing never enables RF: no step here can make the equipment transmit.

## What it uses

| | |
|---|---|
| Programs | `/opt/synwave` (releases, the own Node.js, the links `server`, `studio` and `node`) |
| Settings, certificate, users file | `/etc/synwave` |
| State, users, alarms, audit | `/var/lib/synwave/data` |
| Version list, upgrade journal | `/var/lib/synwave-update` |
| Services | `synwave-server`, `synwave-web`, `synwave-update` (off) |
| Users | one per service, made by systemd (`DynamicUser`); none is added to `/etc/passwd` |
| Ports | `127.0.0.1:8470` (server), `8471` (Studio over HTTPS) |

## Which steps need sudo

| Step | sudo |
|---|---|
| `apt install python3 openssl` | yes |
| Downloading Node.js and the packages | no |
| Signing the packages (on your own computer, never on the machine) | no |
| `manage_cm5.py verify` and `fingerprint` | no |
| `install_cm5.py` without `--apply` (the plan) | no; with `sudo` it can also read existing private files |
| `install_cm5.py --apply` (install, upgrade) | yes |
| `manage_cm5.py rollback` and `uninstall` without `--apply` | no |
| `manage_cm5.py rollback --apply`, `uninstall --apply` | yes |
| `systemctl status`, `journalctl` | status no; the whole journal yes |
| Reading `/etc/synwave/first-admin-token` | yes |
| `backup_machine.py create`, `restore --apply`, `doctor.py` (SYNWAVE-INFRA) | yes |
| `backup_machine.py check` | only if the archive belongs to root |
| Opening port 8471 in your own firewall, if you have one | yes; the installer does not touch it |

## Install

1. On the machine, as your user:

```bash
sudo apt install python3 openssl
git clone https://github.com/JuanenRac/SYNWAVE-OS.git
git clone https://github.com/JuanenRac/SYNWAVE-INFRA.git
base=https://nodejs.org/dist/latest-v22.x
curl -fsSLO "$base/SHASUMS256.txt"
file="$(grep -o 'node-v22\.[0-9.]*-linux-arm64\.tar\.xz' SHASUMS256.txt)"
curl -fsSLO "$base/$file"
grep " $file\$" SHASUMS256.txt | sha256sum -c -
```

2. Packages: the installer takes only signed ones. Each of `synwave-server-X.Y.Z.tgz` and `synwave-studio-X.Y.Z.tgz` needs its `.sha256` and `.sig`, written **on your own computer** by `SYNWAVE-SERVER/tools/sign_package.mjs` (or `SYNWAVE-INFRA/scripts/sign_release.py`) with your private key. It prints the public key. Copy the six files into one folder, `~/packages`, on the machine. A release without `.sig` files cannot be installed.

3. Check and look at the plan, then install. `<public key>` is the 64 hexadecimal digits, `<host>` the name or address the browser will use:

```bash
python3 SYNWAVE-OS/tools/manage_cm5.py verify --packages ~/packages --public-key <public key>
python3 SYNWAVE-OS/tools/install_cm5.py --packages ~/packages --public-host <host> --public-key <public key> \
  --node-archive "$PWD/$file" --node-sha256 "$(grep " $file\$" SHASUMS256.txt | cut -d ' ' -f 1)" --https
sudo python3 SYNWAVE-OS/tools/install_cm5.py --packages ~/packages --public-host <host> --public-key <public key> \
  --node-archive "$PWD/$file" --node-sha256 "$(grep " $file\$" SHASUMS256.txt | cut -d ' ' -f 1)" --https --apply
```

`--https` listens on the machine only. Add `--https-bind 0.0.0.0` to reach Studio from the network. The certificate is self-signed: the browser warns until you trust it (or give your own with `--tls-cert` and `--tls-key`). The dependencies of the server are installed with `npm ci`, which needs the network.

4. Read the token of the first administrator, create your users in Studio, then delete the file:

```bash
sudo cat /etc/synwave/first-admin-token
sudo rm /etc/synwave/first-admin-token
```

## Pair a screen (SYNWAVE-HMI)

The screen reaches the server through the same HTTPS front as the browser (port 8471, `/api` and the live channel `/ws`); the server itself keeps listening on the machine only. So that the screen can reach it from the network, install with `--https --https-bind 0.0.0.0` (or the address of the machine).

The screen trusts the certificate by its SHA-256 fingerprint, which a person confirms. To see it on the machine:

```bash
python3 SYNWAVE-OS/tools/manage_cm5.py fingerprint
```

It prints two lines of 16 bytes, written as the screen writes them, and says whether `synwave-web` presents that certificate now. On the screen, give `https://<address of the machine>:8471`, press Pair, compare both lines and only then accept. The installer prints the same lines when it ends.

The certificate is made once, kept in `/etc/synwave/tls` and never renewed by itself: upgrades, rollbacks and restarts leave it as it is. It changes only when you replace it (`--tls-cert`), remove it or purge the installation, and then every screen has to be paired again. A browser starts to warn when it expires (825 days for the one made here). Keep a backup of it (see below) to move it to a new card.

With `--node /path/to/node` instead of `--node-archive` an existing Node.js 22 is used.

## Upgrade and rollback

Run the install command again with the newer packages in the folder. `--node-archive` is only needed to change Node.js. Give `--https`: without `--start` or `--https` nothing is restarted and nothing can be checked.

- The new version is unpacked beside the old one and a link is switched. When the server or Studio does not answer, the previous programs, unit files and Node.js are put back.
- A run that was cut (power, lost session) is undone by the next `--apply`, which then installs. The settings and the certificate come back with the programs.
- Before the server of a new version starts, its state is copied to `/var/lib/synwave-update/data-before-upgrade` (root only; the history of the readings is left out). With `--start` or `--https` the server is stopped while it is copied. A link inside the data folder stops the upgrade, because the copy would not hold what it points at. When the new version does not answer, the copy is put back. A later `rollback` or a cut run does not touch the state, so that nothing written since is lost.
- Going back later, to the version before the current one:

```bash
python3 SYNWAVE-OS/tools/manage_cm5.py rollback
sudo python3 SYNWAVE-OS/tools/manage_cm5.py rollback --apply
```

Rollback does not change Node.js, settings, certificate or data. To put the state of before the upgrade back by hand, stop `synwave-server`, copy the files of `data-before-upgrade` over the ones of `/var/lib/synwave/data`, keeping their owner (`sudo cp --no-preserve=all -r`), and start it.

## Backup and restore

See `docs/OPERATIONS.md` of SYNWAVE-INFRA. In short, with the state and the users:

```bash
sudo systemctl stop synwave-server
sudo python3 SYNWAVE-INFRA/scripts/backup_machine.py create /root/synwave-all.tgz --data
sudo systemctl start synwave-server
```

```bash
sudo systemctl stop synwave-server
sudo python3 SYNWAVE-INFRA/scripts/backup_machine.py restore /root/synwave-all.tgz --apply
sudo systemctl restart synwave-server synwave-web
```

The archive is not encrypted and holds keys: keep it as carefully as the machine.

## Uninstall

```bash
python3 SYNWAVE-OS/tools/manage_cm5.py uninstall
sudo python3 SYNWAVE-OS/tools/manage_cm5.py uninstall --apply
```

Programs, the own Node.js and the units go; settings, certificate, users and state stay for a later install. `--purge` removes those too. Other software of the machine, the firewall and the system's Node.js are not touched.
