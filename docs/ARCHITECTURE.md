# SYNWAVE-OS architecture

The Linux image of the compute module, with its services, updates and recovery.

It installs the services of the other repositories. The base distribution is Debian.

Flow: Base image (Debian) -> SYNWAVE-OS (services and config) -> Compute module (first boot).

## Update agent

The units and the settings of the update agent of SYNWAVE-SERVER (`systemd/synwave-update.service` and `.path`, `config/update-agent.env`), and what the server needs for it (`systemd/synwave-server.service.d/update.conf`, `config/update.env`), off by default. To use them: copy `dist/update-agent.mjs` of the server package to `/opt/synwave/update-agent/`, the two update settings files to `/etc/synwave/`, the units and the drop-in folder to `/etc/systemd/system/`, enable the agent service and path, then set the public key in both files and the switches. Not tried on a real machine.

## Installing on a compute module

`tools/install_cm5.py` installs signed packages of SYNWAVE-SERVER and SYNWAVE-STUDIO on a Linux arm64 machine that may also run other software. It needs Node.js 22 or newer at `/usr/bin/node`, npm, openssl, Python 3 and systemd.

```bash
python3 tools/install_cm5.py --packages <folder> --public-host <name> --public-key <64 hex digits>          # plan only
sudo python3 tools/install_cm5.py --packages <folder> --public-host <name> --public-key <64 hex digits> --apply
```

- It writes only `/opt/synwave`, `/etc/synwave`, `/var/lib/synwave-update` and the `synwave-*` units. It creates no user (every service uses `DynamicUser`) and does not touch the firewall.
- Ports: the server on `127.0.0.1:8470`, Studio over HTTPS on `8471` (`--https-port`). Ports known to belong to other software of the same machine are refused.
- Nothing is started without `--start` (server) or `--https` (server and HTTPS). HTTPS listens on this computer only until `--https-bind` names the address of the machine.
- Existing settings and certificate are kept on an upgrade. Without `--tls-cert` and `--tls-key` a self-signed certificate is made, which a browser warns about.
- Updates stay switched off, and nobody can sign in until `SYNWAVE_SECURITY_FILE` in `/etc/synwave/synwave.env` names a users file the service can read.

`tools/synwave_web.mjs` (unit `synwave-web.service`, settings `config/web.env`) serves the built Studio over HTTPS and passes `/api` and `/ws` to the server. The proxy drops what a client sends about its address and sets `X-Forwarded-For` itself. Without `SYNWAVE_TRUST_PROXY=1` in `/etc/synwave/synwave.env` (off by default; it needs a SYNWAVE-SERVER that knows it) the limit of failed sign-ins is shared by all clients of the proxy. The installer has not been run on a real machine.

## Today

A service unit for the server with its configuration, the units of the update agent (off by default), an installer for a compute module and a small HTTPS server for Studio, with tests. None of it has been tried on a real machine.

![Architecture](../images/architecture.svg)
