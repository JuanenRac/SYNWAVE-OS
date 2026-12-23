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
| `manage_cm5.py verify` | no |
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

With `--node /path/to/node` instead of `--node-archive` an existing Node.js 22 is used.

## Upgrade and rollback

Run the install command again with the newer packages in the folder. `--node-archive` is only needed to change Node.js. Give `--https`: without `--start` or `--https` nothing is restarted and nothing can be checked.

- The new version is unpacked beside the old one and a link is switched. When the server or Studio does not answer, the previous programs, unit files and Node.js are put back.
- A run that was cut (power, lost session) is undone by the next `--apply`, which then installs.
- Going back later, to the version before the current one:

```bash
python3 SYNWAVE-OS/tools/manage_cm5.py rollback
sudo python3 SYNWAVE-OS/tools/manage_cm5.py rollback --apply
```

Rollback does not change Node.js, settings or data.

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
