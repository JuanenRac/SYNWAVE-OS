# SYNWAVE-OS architecture

The Linux image of the compute module, with its services, updates and recovery.

It installs the services of the other repositories. The base distribution is Debian.

Flow: Base image (Debian) -> SYNWAVE-OS (services and config) -> Compute module (first boot).

## Update agent

The installer (`tools/install_cm5.py`) puts the update agent of SYNWAVE-SERVER (`systemd/synwave-update.service`, `.path`, `config/update-agent.env`) in place, ready to install signed releases. The server takes none until an administrator switches updating on in Studio (upload or GitHub); `manage_cm5.py updates off` keeps the agent from installing, also through upgrades, and `updates on` undoes it. Not tried on a real machine.

## Installing on a compute module

`tools/install_cm5.py` installs signed packages of SYNWAVE-SERVER and SYNWAVE-STUDIO on a Linux arm64 machine that may also run other software. It needs Node.js 22.13 or newer with npm beside it, openssl, Python 3 and systemd. The default is `/usr/bin/node`. Where the system's Node.js is older and other software uses it, unpack Node.js 22 for arm64 into a folder of its own (for example `/opt/node22`) and add `--node /opt/node22/bin/node`: the installed units name that program, the system's own is not changed, and an upgrade without the option keeps it.

```bash
python3 tools/install_cm5.py --packages <folder> --public-host <name> --public-key <64 hex digits>          # plan only
sudo python3 tools/install_cm5.py --packages <folder> --public-host <name> --public-key <64 hex digits> --apply
```

- It writes only `/opt/synwave`, `/etc/synwave`, `/var/lib/synwave-update` and the `synwave-*` units. It creates no user (every service uses `DynamicUser`) and does not touch the firewall.
- Ports: the server on `127.0.0.1:8470`, Studio over HTTPS on `8471` (`--https-port`). Ports known to belong to other software of the same machine are refused.
- Nothing is started without `--start` (server) or `--https` (server and HTTPS). HTTPS listens on this computer only until `--https-bind` names the address of the machine.
- Existing settings and certificate are kept on an upgrade; `--https-bind` and `--https-port`, when given, replace the address and port in `web.env`. Without `--tls-cert` and `--tls-key` a self-signed certificate is made, which a browser warns about.
- It sets `SYNWAVE_DATA_DIR=/var/lib/synwave/data` (state, users and their key). On a first install it makes a random administrator token on the machine: `/etc/synwave/security.json` keeps its SHA-256 and `/etc/synwave/first-admin-token` (root only) the token, which is never printed. Sign in with it in Studio, create the users, then delete that file. systemd hands the server a copy of the security file (`systemd/synwave-server.service.d/security.conf`).
- `SYNWAVE_TRUST_PROXY=1` is set only with `--https`.
- Signing in is needed to read any data: the server answers only `/api/health` and `/api/info` (name, version, state of the service) without a token.
- Updates stay switched off.

`tools/synwave_web.mjs` (unit `synwave-web.service`, settings `config/web.env`) serves the built Studio over HTTPS and passes `/api` and `/ws` to the server. The proxy drops what a client sends about its address and sets `X-Forwarded-For` itself. The server believes it only with `SYNWAVE_TRUST_PROXY=1`, so that failed sign-ins are counted for each client. The installer has not been run on a real machine.

## Installation rehearsal

The check `cm5-rehearsal`, run on a development machine because it needs the other repositories, installs SYNWAVE and NEXUSWAVE together inside a Debian trixie container with systemd that keeps Node.js 20 as the system's and holds the ports of other software. It checks signing in, HTTPS from the network, the live channels, a restart and a second run (`tests/cm5_rehearsal/`). Kernel, firmware, storage and network are those of the development machine, not of the compute module.

## Certificate and state across upgrades

The certificate is made once and then kept, so that a screen paired with its fingerprint keeps working; `manage_cm5.py fingerprint` shows it. An upgrade copies the state of the server before the new version starts.

## Today

A service unit for the server with its configuration, the units of the update agent (off by default), an installer for a compute module and a small HTTPS server for Studio, with tests. None of it has been tried on a real machine. The installer can check packages, go back to the previous version, uninstall and use a Node.js of its own, and its steps are rehearsed in GitHub Actions, which is not a real machine.

It also carries a Linux driver for the signal FPGA over PCIe (`tools/kernel/`, with no call that arms or unmutes) and a tool that loads a signed FPGA image and only prints a plan unless `--apply` is given (`tools/fpga_load.py`). The driver is tried only against a simulated (emulated) FPGA in a virtual machine and compiled for arm64; the register values in the repository are invented examples. Nothing has been tried on a compute module or on an FPGA.

A read-only diagnosis report, with no password or key in it, can be made on the machine (`tools/diagnose_cm5.py`).

The update agent is installed ready, and updating itself stays off until an administrator switches it on in Studio; `manage_cm5.py updates off|on` blocks or allows it on the machine. An administrator can also restart the server from Studio (on in an installed machine, can be switched off) and switch the RF analyzer service on or off (a new installation leaves it off).

The command that updates a compute module takes the installer from the signed package of the latest release and verifies it before running it.

![Architecture](../images/architecture.svg)
