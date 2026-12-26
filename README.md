<!-- =============================================================================
SYNWAVE-OS
Copyright (C) JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
GPL-3.0-or-later - see LICENSE
============================================================================= -->

<p align="center">
  <img src="images/SYNWAVE_BANNER.svg" alt="SYNWAVE-OS banner" width="100%">
</p>

# SYNWAVE-OS

<p align="center">
  <b>English</b> |
  <a href="README_spa.md">Español</a> |
  <a href="README_deu.md">Deutsch</a> |
  <a href="README_fra.md">Français</a> |
  <a href="README_ita.md">Italiano</a> |
  <a href="README_jpn.md">日本語</a> |
  <a href="README_zho.md">简体中文</a> |
  <a href="README_por.md">Português</a>
</p>

**The Linux image of the compute module, with its services, updates and recovery.**

<p align="center">
  <img src="https://img.shields.io/badge/License-GPL%203.0--or--later-D90429.svg" alt="GPL-3.0-or-later">
  <img src="https://img.shields.io/badge/Language-Linux-5E656E.svg" alt="Language: Linux">
  <img src="https://img.shields.io/badge/Version-0.0.8-D90429.svg" alt="Version: 0.0.8">
  <img src="https://img.shields.io/badge/Maturity-scaffolding-0B0B0D.svg" alt="Maturity: scaffolding">
</p>

---

**Honest status:** This repository is at an early stage. Only what is listed below is implemented, and nothing has run on real SYNWAVE hardware.

---

## 📋 At a glance

| | |
|---|---|
| Version | `0.0.8` |
| Maturity | Scaffolding |
| Stack | Linux, systemd, Python |
| Target | Compute module |
| License | GPL-3.0-or-later |
| Tests | 106 (`unittest`) |

## 📡 What it is

The Linux image of the compute module, with its services, updates and recovery.

SYNWAVE is a digital FM (87-108 MHz) and DAB (174-230 MHz) transmitter and exciter project with a low-level RF output for external power amplifiers. These are design targets, not measured figures.

## 🧩 Architecture

<p align="center">
  <img src="images/architecture.svg" alt="Architecture" width="100%">
</p>

It installs the services of the other repositories. The base distribution is Debian.

### Update agent

The installer (`tools/install_cm5.py`) puts the update agent of SYNWAVE-SERVER (`systemd/synwave-update.service`, `.path`, `config/update-agent.env`) in place, ready to install signed releases. The server takes none until an administrator switches updating on in Studio (upload or GitHub); `manage_cm5.py updates off` keeps the agent from installing, also through upgrades, and `updates on` undoes it. Not tried on a real machine.

### Installing on a compute module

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

## 🔧 What is here today

A service unit for the server with its configuration, the units of the update agent (off by default), an installer for a compute module and a small HTTPS server for Studio, with tests. None of it has been tried on a real machine. The installer can check packages, go back to the previous version, uninstall and use a Node.js of its own, and its steps are rehearsed in GitHub Actions, which is not a real machine.

It also carries a Linux driver for the signal FPGA over PCIe (`tools/kernel/`, with no call that arms or unmutes) and a tool that loads a signed FPGA image and only prints a plan unless `--apply` is given (`tools/fpga_load.py`). The driver is tried only against a simulated (emulated) FPGA in a virtual machine and compiled for arm64; the register values in the repository are invented examples. Nothing has been tried on a compute module or on an FPGA.

A read-only diagnosis report, with no password or key in it, can be made on the machine (`tools/diagnose_cm5.py`).

The update agent is installed ready, and updating itself stays off until an administrator switches it on in Studio; `manage_cm5.py updates off|on` blocks or allows it on the machine. An administrator can also restart the server from Studio (on in an installed machine, can be switched off) and switch the RF analyzer service on or off (a new installation leaves it off).

The command that updates a compute module takes the installer from the signed package of the latest release and verifies it before running it.

## 📊 Project status

| Item | State |
|---|---|
| Structure, tests and CI | 🟡 |
| Features | 🟡 |
| Validation on real hardware | 🔴 |

🟡 started, 💡 planned, 🔴 not done.

## 📂 Repository structure

```text
SYNWAVE-OS/
├── .github/
│       # Workflows and templates
├── config/
│       # Configuration
├── docs/
│       # Documentation and figure sources
├── images/
│       # Banner, icon and figures
├── systemd/
│       # Service units
├── tests/
│       # Tests
├── tools/
│       # Repository tools and validator
├── README.md, README_deu.md, README_fra.md, README_ita.md
│   README_jpn.md, README_por.md, README_spa.md, README_zho.md
│       # This document in eight languages
├── CODE_OF_CONDUCT.md, CONTRIBUTING.md, SECURITY.md
│   SUPPORT.md
│       # Contribution, conduct, security and support
├── .gitattributes, .gitignore
│       # Git settings
├── build-test.bat, build-test.sh, build.bat, build.sh
│   test.bat, test.sh
│       # Build, test and run launchers
├── CHANGELOG.md
│       # Change history
├── LICENSE
│       # License text
└── synwave.project.json
        # Project manifest
```

<p align="center">
  <img src="images/repository-structure.svg" alt="Repository structure" width="100%">
</p>

## 🚀 Getting started

Check the repository, then build and test it. Builds also run in GitHub Actions.

```bash
python tools/synwave_ci_validate.py
python -m compileall -q tools tests
python -m unittest discover -s tests -v
```

## 🛡️ Safety

Nothing transmits by default. Arming is separate from configuring, the independent hardware RF inhibit has the last word, and a stale or missing value is unknown, never good. Transmitting requires a licence in most countries.

## 🔗 Related repositories

**SYNWAVE** is made of independent repositories. Each one has its own version, its own tests and its own README; this is the whole family:

* **[SYNWAVE-CORE](https://github.com/JuanenRac/SYNWAVE-CORE)** - The shared model of SYNWAVE: the contracts and definitions the other repositories build on.
* **[SYNWAVE-DOCS](https://github.com/JuanenRac/SYNWAVE-DOCS)** - The public documentation of SYNWAVE and the tools that draw the brand and write the README files of every repository.
* **[SYNWAVE-SERVER](https://github.com/JuanenRac/SYNWAVE-SERVER)** - The server of SYNWAVE: the single point that clients talk to for API, state and orchestration.
* **[SYNWAVE-STUDIO](https://github.com/JuanenRac/SYNWAVE-STUDIO)** - The web application to configure and operate SYNWAVE from a computer.
* **[SYNWAVE-HMI](https://github.com/JuanenRac/SYNWAVE-HMI)** - The local console of the equipment, on an ESP32-P4 touch display.
* **[SYNWAVE-ANDROID](https://github.com/JuanenRac/SYNWAVE-ANDROID)** - The Android application to supervise and control SYNWAVE from a phone or tablet.
* **[SYNWAVE-IOS](https://github.com/JuanenRac/SYNWAVE-IOS)** - The iPhone application to supervise and control SYNWAVE, a port of the Android one.
* **[SYNWAVE-WATCH-ANDROID](https://github.com/JuanenRac/SYNWAVE-WATCH-ANDROID)** - The Wear OS application for alerts and a short status summary on the wrist.
* **[SYNWAVE-MEDIA](https://github.com/JuanenRac/SYNWAVE-MEDIA)** - Media ingest: sources, buffers, resampling and metadata before encoding.
* **[SYNWAVE-ENCODER](https://github.com/JuanenRac/SYNWAVE-ENCODER)** - The encoding engines of SYNWAVE, developed by the project.
* **[SYNWAVE-MUX](https://github.com/JuanenRac/SYNWAVE-MUX)** - Multiplexing per broadcast standard, for FM and DAB.
* **[SYNWAVE-BROADCAST](https://github.com/JuanenRac/SYNWAVE-BROADCAST)** - Scheduling and coordination of the services on air: profiles, continuity and failover.
* **[SYNWAVE-CONTROL](https://github.com/JuanenRac/SYNWAVE-CONTROL)** - The boundary between the services and the hardware: abstraction, drivers and supervision.
* **[SYNWAVE-FPGA](https://github.com/JuanenRac/SYNWAVE-FPGA)** - The FPGA design: the real-time part of the signal path and its hardware guards.
* **[SYNWAVE-RF](https://github.com/JuanenRac/SYNWAVE-RF)** - RF control: profiles, permission to transmit, calibration data and telemetry.
* **[SYNWAVE-RF-ANALYZER](https://github.com/JuanenRac/SYNWAVE-RF-ANALYZER)** - Acquisition and measurement on a coupled sample of the output signal.
* **[SYNWAVE-HARDWARE](https://github.com/JuanenRac/SYNWAVE-HARDWARE)** - The design files of the carrier board: converters, clocks, low-level RF and interlock.
* **[SYNWAVE-PA](https://github.com/JuanenRac/SYNWAVE-PA)** - The design of separate FM and DAB power amplifier stages with their filters and cooling.
* **[SYNWAVE-POWER](https://github.com/JuanenRac/SYNWAVE-POWER)** - The design of the power supplies, DC distribution, protections and power-up order.
* **[SYNWAVE-FIRMWARE](https://github.com/JuanenRac/SYNWAVE-FIRMWARE)** - The firmware of the controllers inside the modules: amplifier pallets, supplies and auxiliary supervisor.
* **SYNWAVE-OS** (this repository) - The Linux image of the compute module, with its services, updates and recovery.
* **[SYNWAVE-INFRA](https://github.com/JuanenRac/SYNWAVE-INFRA)** - Delivery: packaging, signing, component lists, deployment and rollback.
* **[SYNWAVE-TOOLS](https://github.com/JuanenRac/SYNWAVE-TOOLS)** - Developer tools: validators, diagnostics, log analysis and laboratory helpers.
* **[SYNWAVE-TEST](https://github.com/JuanenRac/SYNWAVE-TEST)** - Simulators, conformance vectors and test benches for the whole ecosystem.
* **[SYNWAVE-SDK](https://github.com/JuanenRac/SYNWAVE-SDK)** - Client libraries for programs that use the public API of SYNWAVE.
* **[SYNWAVE-UPDATER](https://github.com/JuanenRac/SYNWAVE-UPDATER)** - Finds, installs and updates the SYNWAVE repositories on a computer, one project at a time, from the command line or a window in eight languages.

## 👤 Author

**JuanenRac (Electro Hobby 3D)** · electrohobby3d@gmail.com

## 📄 License

See [LICENSE](LICENSE) (GPL-3.0-or-later).
