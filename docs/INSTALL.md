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
| Services | `synwave-server`, `synwave-web`, `synwave-analyzer` (simulation, off), `synwave-update` and `synwave-control` (run only when the server asks) |
| Users | one per service, made by systemd (`DynamicUser`); none is added to `/etc/passwd` unless you ask for fixed users (below) |
| Ports | `127.0.0.1:8470` (server), `8471` (Studio over HTTPS), `127.0.0.1:8472` (RF analyzer) |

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
| `system_cm5.py ... --apply` (the optional settings below) | yes |

## One command

On the machine (needs `git`, `python3`, `openssl` and the network). It installs, or updates what is installed, with the latest published releases; on a first installation it brings its own Node.js 22 and leaves the one of the system alone. It also installs `python3-numpy` (RF analyzer) and `libfaad2` (sound of DAB+ in the software receiver) with apt when they are missing.

```bash
d=$(mktemp -d) && git clone -q --depth 1 https://github.com/JuanenRac/SYNWAVE-OS.git "$d" && sudo python3 "$d/tools/update_cm5.py" --lan --apply
```

The installer it runs comes from the signed package of the latest release of SYNWAVE-OS and is checked (checksum and signature) before anything of it runs. A release without a signed package is refused; `--unsigned-installer` takes its source instead, which nothing verifies.

Without `--apply` it only prints the plan. `--lan` opens Studio (port 8471) to the network; leave it out to keep what is installed, or this computer only on a first installation. After the change it checks the services, the ports, HTTPS with the certificate of the machine and Studio, and ends with `CHECK=PASS` or `CHECK=FAIL`.

The services that use much processor and memory are not switched on unless you ask: a new installation leaves the DAB+ stations service (encoder and multiplexer) and the RF analyzer stopped and disabled, and an update keeps each as you left it. Add `--start-stations` and `--start-analyzer` to the command above, or later:

```bash
sudo python3 "$d/tools/manage_cm5.py" stations on --apply    # or off
sudo python3 "$d/tools/manage_cm5.py" analyzer on --apply    # or off
```

The same command with other options:

```bash
sudo python3 "$d/tools/update_cm5.py" --rollback --apply   # back to the version before
sudo python3 "$d/tools/update_cm5.py" --lan --apply --no-broadcast --no-control   # without those two
python3 "$d/tools/update_cm5.py" --check                   # only check, changes nothing
```

## When something does not work: one report

```bash
d=$(mktemp -d) && git clone -q --depth 1 https://github.com/JuanenRac/SYNWAVE-OS.git "$d" && sudo python3 "$d/tools/diagnose_cm5.py"
```

It only reads and prints: the machine (disk, memory, temperature, addresses), the installed versions, the services and who listens on their ports, the checks of `--check`, the state of the DAB+ stations (no stream address) and the last warnings of the services. No password, token or key is printed, and whatever looks like one in a journal line becomes `***`; read it once before you send it.

The report also says what is switched on or off (fixed users, firewall, VPN, time sources, analyzer, update agent, discovery) and how the last order for Debian packages from Studio ended.

## DAB+ chain

The same command then installs, each part from the latest release of its repository:

| Part | What it leaves |
|---|---|
| SYNWAVE-MUX | service `synwave-stations` (`127.0.0.1:8480`, ETI on `9101`, EDI on `9100`, loopback only; off until you switch it on), with ffmpeg, alsa-utils and the encoder; the server is pointed at it, so Studio and the screen create and edit the multiplex |
| SYNWAVE-ENCODER | `synwave-encoderd` and `synwave-aacenc` in `/opt/synwave/encoder`, from the signed package of its release, installed before the stations service; no service of its own |
| SYNWAVE-TOOLS | the command `synwave-tools receiver`, `inspector`, `convert` or `discover`, with the native receiver `synwave-rx` |

Each of the three comes from the signed package of the latest release of its repository (`synwave-mux-X.Y.Z.tgz`, `synwave-encoder-X.Y.Z.tgz`, `synwave-tools-X.Y.Z.tgz`, with `.sha256` and `.sig`; on x86-64 the ones ending in `-amd64.tgz`), checked before anything of it is run, and nothing is compiled on the machine. A release without the package is refused and said. `--unsigned-dab` (off) takes such a part from the source of its release and compiles it, as root, which nothing verifies.

Which encoder the stations use is decided by SYNWAVE-MUX (`docs/STATIONS.md`): releases that bring the encoder of SYNWAVE use it as shipped, with ODR-AudioEnc and ODR-PadEnc (ODR-AudioEnc is in Debian `non-free`) installed as the fallback; `--no-odr` leaves ODR out. Older releases encode with ODR-AudioEnc.

The stations service comes with ten example stations for laboratory tests only (see `docs/STATIONS.md` of SYNWAVE-MUX). There is no radio output. A part that cannot be installed is said and the command ends with an error; the rest stays. `--no-dab` leaves the three out. `--rollback` does not change them.

## BROADCAST and CONTROL

The same command then installs the programs of these two, each from the signed ARM64 package of its latest release
(`synwave-broadcast-X.Y.Z.tgz`, `synwave-control-X.Y.Z.tgz`, with `.sha256` and `.sig`). A release without that package is
left out and said, and its services stay off.

| Part | Services, enabled and started the first time | What they can do |
|---|---|---|
| SYNWAVE-BROADCAST | `synwave-fm` | FM figures and RDS data on a simulated signal; `/etc/synwave/fm.conf` has every part off |
| SYNWAVE-BROADCAST | `synwave-broadcastd` | supervises and switches two EDI sources. As written it listens on this computer only (`127.0.0.1:9301` TCP, `127.0.0.1:9302` UDP) and has no output; until something sends to it, it reports both sources as not healthy |
| SYNWAVE-CONTROL | `synwave-supervisor` | the **simulated** supervisor; the server takes the state of the transmitter and the mute from it |

None has a radio output or moves hardware, and arming and activating from the server stay refused by the supervisor.
The simulated supervisor needs limits: with none of the unit in `/etc/synwave/supervisor/limits.cfg`, it uses the
invented example of its package (`limits.example.cfg`), and the diagnosis report says so. To give your own, switch it on
again with `--limits` (see below).

- Each part that does not stay up, or after which the server does not answer, is put back as it was; the other one and
  the rest of SYNWAVE stay installed, and the command ends with an error.
- A later run updates the programs and keeps what you switched off (`manage_cm5.py onair|broadcastd|supervisor off`) off.
  An older version than the installed one is refused.
- `update_cm5.py --rollback --apply` also takes these two back to their version before, when there is one.
- `--no-broadcast` and `--no-control` leave them out of a run; what is installed is not touched.

Rehearsed in a container on an arm64 runner with programs built from their sources, **not on a real machine**.

## RF analyzer (simulation)

When the folder of packages holds the signed wheel of SYNWAVE-RF-ANALYZER (`synwave_analyzer-X.Y.Z-py3-none-any.whl` with its `.sha256` and `.sig`, written by `SYNWAVE-SERVER/tools/sign_package.mjs`), the installer adds the service `synwave-analyzer` and sets `SYNWAVE_ANALYZER_URL=http://127.0.0.1:8472` in `/etc/synwave/synwave.env`. The one command downloads it by itself when the latest release of the analyzer is signed, and says so when it is not. It needs NumPy of the system (`sudo apt install python3-numpy`); without it the rest is installed and the analyzer is left out.

A new installation leaves it switched off (`--start-analyzer`, `analyzer on` below, or an administrator from Studio), and an upgrade keeps it as you left it. It runs **in simulation**: a synthetic signal, receive only, and every answer marked as simulated, also in Studio. It listens on this computer only and needs no receiver. Its settings are in `/etc/synwave/analyzer.json` (restart `synwave-analyzer` after a change; for the simulated DAB multiplex use a frequency of band III, `sample_rate_hz` 2048000, `tune_offset_hz` 0 and `channel_width_hz` 1536000). To switch it off, which upgrades keep, and on again:

```bash
sudo python3 SYNWAVE-OS/tools/manage_cm5.py analyzer off --apply
sudo python3 SYNWAVE-OS/tools/manage_cm5.py analyzer on --apply
```

On a first installation read the token of the first administrator, create your user in Studio and delete the file (step 4 below). The sections below do the same by hand.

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

With `--node /path/to/node` instead of `--node-archive` an existing Node.js 22.13 or newer is used.

## Pair an app (QR and discovery)

The installer names the certificate and the HTTPS port to the server (`SYNWAVE_CERT_FILE`, `SYNWAVE_PUBLIC_PORT` in `/etc/synwave/synwave.env`), so the QR that pairs an app carries the fingerprint. Pairing is off until an administrator switches it on in Studio. Discovery is on from the factory and answers on 18546/udp of the local network; `SYNWAVE_DISCOVERY=0` in `synwave.env` or an administrator switches it off. The firewall of `system_cm5.py` lets that port in from the networks of `--allow-from` only, and not at all while discovery is off: after changing the switch, run `firewall try` and `confirm` again.

## Restart, updates and the analyzer from Studio

- **Restart.** An administrator restarts the server from Studio, with a confirmation; it is written to the audit and everybody signs in again. `SYNWAVE_RESTART_ENABLED=0` in `/etc/synwave/synwave.env` switches that off. The server refuses it during the first 75 seconds after a start.
- **Updates.** The update agent (`synwave-update.path`) is ready to install signed releases, and the server takes none until an administrator switches updating on in Studio (upload or GitHub). The agent checks the signature with the key in `/etc/synwave/update-agent.env`, which only root writes. `sudo python3 SYNWAVE-OS/tools/manage_cm5.py updates off --apply` keeps it from installing, also through upgrades; `updates on` undoes it. Not tried on a real machine.
- **What can be updated.** Server, Studio, RF analyzer, multiplexer and station service, encoder, tools, the files of SYNWAVE-OS (`synwave-os-apply` writes them and puts the previous ones back when the server or Studio do not answer) and the update agent, each from the signed package of its release or uploaded as a file, and each with its previous version kept. Parts the machine does not have are installed by the command above, not from Studio. A machine installed before this needs that command run once more to bring the new agent.
- **Debian packages.** Off from the factory (`updates.system` in Studio). `synwave-system-update` (root) lists what `apt-get upgrade` would change and upgrades that list only; `reboot_required` is shown and the machine is never restarted by itself.
- **RF analyzer.** The server leaves a request and `synwave-control` (root) does the same as `manage_cm5.py analyzer on|off`; the server restarts.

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

## Old releases

Each upgrade keeps what it installed under `/opt/synwave/releases`. `sudo python3 SYNWAVE-OS/tools/manage_cm5.py prune` lists what nothing can go back to (of each part the version in use and the one before stay, and whatever a link points at), and `--apply` removes it. It is never done by itself.

## Services

`synwave-server` and `synwave-web` tell systemd they are ready when they answer, not when the process exists (`Type=notify`), and are started again when they stop answering for 30 seconds. A service that fails five times in ten minutes stays stopped: look at `journalctl -u synwave-server`, then `sudo systemctl reset-failed` and start it. Their memory and CPU are limited (server 1 GB and 150 %, web 256 MB and 50 %).

## Broadcast files and supervisor

The parts of SYNWAVE-BROADCAST and SYNWAVE-CONTROL beside the server. `install_cm5.py` alone leaves them off; the one
command installs them from their packages and switches them on (see above). They can also be switched by hand, with
programs built on the machine or on another arm64 one and given with `--program`. Without `--apply` only the plan is
printed.

```sh
# SYNWAVE-BROADCAST: cargo build --release
sudo python3 tools/manage_cm5.py onair on --program target/release/synwave-fm --apply
# SYNWAVE-CONTROL: cmake -S . -B build && cmake --build build --target synwave-supervisor-sim
sudo python3 tools/manage_cm5.py supervisor on --program build/synwave-supervisor-sim --limits limits.cfg \
    --reference-limits reference.cfg --require-first-reference --apply
sudo python3 tools/manage_cm5.py broadcastd on --program target/release/synwave-broadcastd --apply
sudo python3 tools/manage_cm5.py supervisor off --apply
sudo python3 tools/manage_cm5.py broadcastd off --apply
sudo python3 tools/manage_cm5.py onair off --apply
```

`onair` gives the server `SYNWAVE_EWS_FILE` and `SYNWAVE_BROADCAST_STATUS_FILE`, in `/var/lib/synwave-air`, a folder
shared with `synwave-fm`. `/etc/synwave/fm.conf` is written with every part off: a warning also needs `ews = on` there
and `SYNWAVE_EWS=1` in `synwave.env`.

`supervisor` starts the **simulated** supervisor and points the server at it. It runs without `--socket-arm`: stop and
mute reach it, arm and activate from the server do not. The limits are those of the unit, none are assumed. The time
without reference is counted only with `--reference-limits`; `--require-first-reference` is the strict option, off
unless given each time the command is run. Both stay on after an upgrade.

## Optional system settings

The installer never applies these. `tools/system_cm5.py` prints what each command would do; it changes something only with `--apply`, and each one has a way back. `python3 SYNWAVE-OS/tools/system_cm5.py status` shows what is on. They were rehearsed in containers on an arm64 runner, **not on a real machine**: keep a way to reach the machine (screen and keyboard) the first time.

### Fixed users

```bash
sudo python3 SYNWAVE-OS/tools/system_cm5.py users on --apply
sudo python3 SYNWAVE-OS/tools/system_cm5.py users off --apply
```

Creates `synwave-server` and `synwave-web` (no password, no shell), moves the state to `/var/lib/synwave` for the server alone and restarts the running services. When the server does not answer, the previous users come back by themselves. `off` removes the two users again.

### Firewall

```bash
sudo python3 SYNWAVE-OS/tools/system_cm5.py firewall try --allow-from 192.168.1.0/24 --apply
sudo python3 SYNWAVE-OS/tools/system_cm5.py firewall confirm --apply
sudo python3 SYNWAVE-OS/tools/system_cm5.py firewall off --apply
```

`try` loads the rules and **undoes them by itself** after 180 seconds (`--seconds`), or at a restart, unless you `confirm` them: before confirming, open a new SSH session and Studio. By default the rules only guard SYNWAVE (port 8471 for the networks you name, 8470 for this machine) and leave SSH and other software as they are. `--closed` turns away everything that is not listed, for a machine that runs SYNWAVE alone: it asks for `--ssh-from <network>` (or `--no-ssh`) and `--keep-open 8883/tcp` for other ports. The rules live in their own table (`inet synwave`).

### VPN (WireGuard)

```bash
sudo apt install wireguard-tools nftables
sudo python3 SYNWAVE-OS/tools/system_cm5.py vpn on --endpoint <public name or address> --apply
sudo python3 SYNWAVE-OS/tools/system_cm5.py vpn add phone --out phone.conf --apply
sudo python3 SYNWAVE-OS/tools/system_cm5.py vpn remove phone --apply
sudo python3 SYNWAVE-OS/tools/system_cm5.py vpn off --apply
```

Off until you switch it on. A device reaches Studio (port 8471) and nothing else. Forward only the VPN port (51820/udp, `--port`) of your router to the machine, and never open Studio to the Internet. Studio has to listen on the network (`--https-bind 0.0.0.0`); the self-signed certificate does not name the VPN address, so the browser warns: compare the fingerprint. `phone.conf` holds the private key of the device: import it and delete it, or make the key in the device and give `--public-key`. `vpn off --forget` also removes the keys. With the closed firewall, run `firewall try` and `confirm` again after `vpn on`.

### Time

```bash
sudo apt install chrony
sudo python3 SYNWAVE-OS/tools/system_cm5.py time on --apply
sudo python3 SYNWAVE-OS/tools/system_cm5.py time off --apply
```

Adds authenticated time sources (NTS) to chrony; `--server <host>` names your own, `--no-nts` for plain NTP. Installing chrony replaces the time service of the system.

## Base image

`sudo tools/build_image.sh <folder>` (arm64, `mmdebstrap`) builds a root file system of Debian trixie with the packages of `tools/image_packages.txt`, and the lists of packages and files to compare two builds. It is not a bootable card: the kernel, the boot loader and the partitions of the board are not in it. GitHub Actions builds it twice and installs SYNWAVE on it from a clean start.

## Uninstall

```bash
python3 SYNWAVE-OS/tools/manage_cm5.py uninstall
sudo python3 SYNWAVE-OS/tools/manage_cm5.py uninstall --apply
```

Optional settings that are on (firewall, VPN, time sources, fixed users) are switched off. Programs, the own Node.js and the units go; settings, certificate, users and state stay for a later install. `--purge` removes those too. Other software of the machine, its own firewall rules and the system's Node.js are not touched. The users `synwave-server` and `synwave-web`, when they were made, are removed with `--purge`.
