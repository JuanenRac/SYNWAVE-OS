# Changelog

All notable changes to this project are documented here.

## [Unreleased]

- `update_cm5.py` takes the installer from the signed package of the latest SYNWAVE-OS release and verifies it before running it. A release without a signed package is refused; the new option `--unsigned-installer` (off by default) takes its source instead.
- Putting back the copy of the state of the server never writes through a link found in the data folder.
- `system_cm5.py users on|off` leaves links in the history alone when it changes owners.
- README files and architecture page (eight languages) brought up to date with what is merged.
- `update_cm5.py` installs the DAB+ chain (SYNWAVE-MUX, SYNWAVE-ENCODER, SYNWAVE-TOOLS with `synwave-rx`) only from the signed packages of their latest releases, on arm64 and amd64, and compiles nothing; a part without one is refused. The new option `--unsigned-dab` (off by default) takes its source instead.

## [0.0.8] - Install and start the FM engine, broadcast and supervisor services

- `update_cm5.py` also installs SYNWAVE-BROADCAST and SYNWAVE-CONTROL, from the signed ARM64 package of their latest releases (checksum and signature verified), and enables and starts `synwave-fm`, `synwave-broadcastd` and the simulated `synwave-supervisor` the first time. None has a radio output or moves hardware. A release without a signed package is left out and said. A part that does not stay up is put back as it was; `--rollback` takes them back too, and `--no-broadcast` and `--no-control` leave them out. What was switched off stays off. Rehearsed in a container on arm64, not on a real machine.
- `manage_cm5.py broadcastd on|off`: `synwave-broadcastd` as a service, with inputs on this computer only and no output, and its figures read by the server.
- The simulated supervisor installed by the one command uses the invented example limits of its package while there are none of the unit; the diagnosis report says so.

## [0.0.7] - Updates from a client, system packages, on-air files and supervisor switch

- `manage_cm5.py onair on|off`: the server gets the order file of a warning and the status file of `synwave-fm` (SYNWAVE-BROADCAST) in a folder they share, with `synwave-fm` as a service. Off as installed.
- `manage_cm5.py supervisor on|off`: the simulated supervisor of SYNWAVE-CONTROL as a service the server uses, with the limits of the unit, the reference limits and the strict reference option. Off as installed.
- `manage_cm5.py prune` removes the old releases that nothing can go back to; it only lists them until `--apply`, and never runs by itself.
- The diagnosis report says what is switched on or off on the machine and how the last Debian update from Studio ended, and lists the two units that apply them.
- README files and architecture page (eight languages) brought up to date with what is merged.
- Debian packages of the machine from Studio: `synwave-system-update` lists what would be upgraded and upgrades exactly that list (no package removed, never a new release of the distribution, never a restart of the machine). The server offers it only when an administrator switches it on.

- Package build (started by hand) of SYNWAVE-OS, so that its files can be signed, published and installed from Studio.

- Operating system files updatable from Studio: `synwave-os-apply.service` writes the units, the web front and the control scripts of a signed SYNWAVE-OS package, restarts what was running and puts the previous files back when the server or Studio do not answer. An installation keeps the files of its release to go back to.
- The installer and the update command keep the parts installed by the update agent (multiplexer, encoder, tools and the agent itself) consistent.

- An administrator can restart the server from Studio in an installed machine (`SYNWAVE_RESTART_ENABLED=1` in the unit; `0` in `synwave.env` switches it off), and the unit allows ten starts in ten minutes.
- The update agent is installed ready (`synwave-update.path` enabled), so that updating can be switched on from Studio; the ways of updating stay off until then. New: `manage_cm5.py updates off|on`, kept through upgrades.
- The RF analyzer can be switched on and off from the server: `synwave-control.path` and `synwave-control.service` do the request. A new installation still leaves it off and disabled, and an upgrade keeps what was chosen.

## [0.0.6] - Heavy services off unless asked, own encoder installed and discovery in the firewall

- The RF analyzer service has a home folder of its own (`/var/lib/synwave-analyzer`) for its calibration profiles; without it a current analyzer stopped at start.
- The server is told the certificate of the HTTPS front and its port (`SYNWAVE_CERT_FILE`, `SYNWAVE_PUBLIC_PORT`), so that the QR that pairs an app and the discovery answer carry the fingerprint; a value set by hand is kept.
- The heavy services are no longer switched on unless asked: a new installation leaves the DAB+ stations service and the RF analyzer stopped and disabled (`update_cm5.py --start-stations`, `--start-analyzer`; `install_cm5.py --start-analyzer`), and an update keeps each as it was, on or off. New: `manage_cm5.py stations on|off`.
- The one command builds the encoder of SYNWAVE before the stations service and, when the stations installer of SYNWAVE-MUX can use it, hands it over; ODR-AudioEnc stays as the fallback unless `--no-odr`.
- Firewall: the discovery port (18546/udp), on from the factory, is let in for the networks of `--allow-from` only, and not at all while discovery is switched off (`SYNWAVE_DISCOVERY=0` or an administrator).
- HTTPS front: the level stream reaches the client piece by piece, and a stream the server cuts is cut for the client too.
- Release rehearsal: a step by step case (`tests/release_rehearsal/guide.sh`) brings both ecosystems to a stand-in of the compute module as a normal user, over the releases before and on an empty machine, with the FM chain linked to Studio, a simulated transmitter node, restart and way back.

## [0.0.5] - Diagnosis report of the machine and update of the DAB+ chain

- README (eight languages) and architecture page: what the repository does today and the current number of automated tests.
- CI: a push starts the workflow only on `main`, so a pull request is checked once.

### Added

- `tools/diagnose_cm5.py`: one read-only report of a machine to send when something does not work (services, ports, versions, checks, DAB+ stations, last warnings), with no password, token or key in it. `update_cm5.py` names it when its checks fail.
- `update_cm5.py` records the version of the stations service it installed.
- The release rehearsal also updates the previous releases with the DAB+ chain, goes back and updates again, and runs the report on the installed machine.

## [0.0.4] - The install command covers the whole DAB chain

### Added

- `tools/update_cm5.py` leaves the whole DAB+ chain ready: the streaming stations service of SYNWAVE-MUX (ffmpeg, ODR-AudioEnc, ODR-PadEnc, alsa-utils) with the server pointed at it, the encoder programs of SYNWAVE-ENCODER and the SYNWAVE-TOOLS programs (command `synwave-tools`), each from its latest release; it also installs NumPy for the RF analyzer, checks every part and says what could not be installed. `--no-dab` leaves the chain out. No radio output.
- `manage_cm5.py uninstall` also removes the stations service and the `synwave-tools` command; the installer no longer refuses a machine where the stations installer ran first.
- `tools/update_cm5.py` installs `libfaad2` of the system with apt when it is missing, for the DAB+ sound of the software receiver of SYNWAVE-TOOLS; when it cannot, it says so and the rest is installed as before.
- The installer also installs the RF analyzer when the signed wheel of SYNWAVE-RF-ANALYZER is beside the packages: service `synwave-analyzer` on `127.0.0.1:8472`, running in simulation (synthetic signal, receive only, marked as simulated), with `SYNWAVE_ANALYZER_URL` of the server pointed at it. It needs `python3-numpy`; without it, or without a signed wheel, the rest is installed as before. `manage_cm5.py analyzer off|on` switches it off and on, and upgrades keep that choice. Rehearsed in GitHub Actions (arm64 container, not the board).

- The release rehearsal also installs SYNWAVE and NEXUSWAVE on the same stand-in, each with its own command.
- `tools/update_cm5.py`: one command that installs SYNWAVE, or updates what is installed, with the latest published releases (packages verified by the installer), checks the services, ports, HTTPS and Studio afterwards, and goes back with `--rollback`. A new rehearsal in GitHub Actions (arm64 container, not the board) installs from a clean machine and updates older installations with it.

### Changed

- Project manifest: `evidence` is now `simulator`, from `tests/fpga_emulator/guest_test.c` (the driver against a simulated device in QEMU, workflow of the FPGA driver). The maturity does not change; nothing has run on hardware.
- README (eight languages): the number of automated tests is the one the CI of main runs.

## [0.0.3] - FPGA driver, upgrade rehearsal and system hardening

- New rehearsal in GitHub Actions (arm64 container, not the board): an installation of the latest published release with accounts and settings is upgraded to main, taken back and restored from a copy.
- The installer asks for Node.js 22.13 or newer, the oldest one SYNWAVE-SERVER runs on; before, any 22 was accepted.
- README and architecture page (eight languages) say that Node.js 22.13 or newer is needed and describe the FPGA driver, tried only against a simulated device.
- README and architecture page written again from the shared sources: the number of automated tests of the CI.
### Added

- `tools/kernel/`: Linux driver `synwave_fpga` of the signal FPGA over PCIe (`/dev/synwave0`): control frames through the mailboxes, heartbeat as given (it never beats by itself), DMA rings and buffers per channel, time, events and loading of a working image. It has no call that arms or unmutes. The register map of a unit is given at build time; the values in the repository are invented examples.
- `tools/fpga_load.py`: loads a signed image over PCIe or over JTAG (openFPGALoader, only with the GPIO lines named). It prints a plan unless `--apply` is given, checks signature, SHA-256 and variant before sending, tries the current image twice and the previous one once. Tandem is not implemented.
- `tests/fpga_emulator/`: a simulated FPGA as a PCI device of QEMU and the "FPGA driver" workflow, which boots a virtual machine and tries the driver against it (1000 loads and unloads, faults, random calls, removal while in use) and compiles it for arm64 with the Debian kernels. Simulation only: nothing has been tried on the compute module or on an FPGA.
- `tools/system_cm5.py`, optional system settings that the installer never applies by itself, each printed as a plan unless `--apply` is given and each with a way back: fixed users for the services; an nftables firewall that undoes itself unless confirmed (only the ports of SYNWAVE by default, everything with `--closed`); a WireGuard VPN that reaches Studio only; NTS time sources for chrony. Uninstalling switches them off.
- `synwave-server` and `synwave-web` tell systemd they are ready when they answer (`Type=notify`), are started again when they stop answering, and have memory, CPU and restart limits.
- `tools/build_image.sh` builds the base root file system (Debian trixie arm64) of the compute module. A new rehearsal in GitHub Actions builds it twice, compares the builds, installs on it and switches every optional setting on and off, seen from a second machine. Not a bootable card and not tried on a real machine.
- `manage_cm5.py fingerprint` shows, without root, the SHA-256 fingerprint of the certificate as SYNWAVE-HMI writes it, checked against the certificate `synwave-web` presents; the installer prints it too. `docs/INSTALL.md` says how to pair a screen.
- An upgrade copies the state of the server (without the history of the readings) to `/var/lib/synwave-update/data-before-upgrade` before the new version starts, also through the link systemd makes for the state folder, and puts it back when that version does not answer.

### Fixed

- A failed upgrade also puts back the settings files, the certificate and its key; before, only programs, unit files and Node.js came back, so `--tls-cert` or a new HTTPS port stayed.
- The installer no longer makes a new certificate when only one of the certificate and its key is there, and refuses a `--tls-cert` that does not fit `--tls-key`. A new certificate is written beside and then named.

### Changed

- The project manifest and the texts of the README files (eight languages) describe what the repository does today in place of calling it a skeleton.
- README (eight languages) brought up to date from the shared sources: what is here today and the features row of the status table now say what is in the repository.
- The installation rehearsal signs the NEXUSWAVE packages with the key of the run and passes `--apply` to the NEXUSWAVE installer when it takes it.

## [0.0.2] - First release

### Added

- `--node-archive` and `--node-sha256` in the installer: an official Node.js 22 archive, checked by its SHA-256, is unpacked into `/opt/synwave` for SYNWAVE alone.
- `tools/manage_cm5.py`: `verify` checks signed packages without root, `rollback` goes back to the previous version and `uninstall` removes programs and units, keeping settings and data unless `--purge` is given. Rollback and uninstall only print a plan without `--apply`.
- An upgrade is undone as a whole (programs, unit files, Node.js) when the server or Studio does not answer, and a cut run is undone by the next one.
- `docs/INSTALL.md`: installing, upgrading, backup, uninstalling and which steps need sudo.
- The installation rehearsal also covers the own Node.js, a failed upgrade, rollback, backup and restore, and uninstall. Still not a real machine.

### Security

- The test of the HTTPS front asks for TLS 1.2 or newer and its stand-in server drops line breaks from the header it echoes (code scanning alerts). The front itself does not change.
- The stand-in for other software in the installation rehearsal holds its ports on loopback instead of on every network interface.

### Fixed

- `--https-bind` and `--https-port` given on a later run of the installer are now written into the installed `web.env`; before, the old values stayed and the plan showed the new ones. Without the options the installed values are kept, and with `--https` the address of Studio is added to the origins the server accepts.
- The installer refuses ports 18190 and 18543 (NEXUSWAVE), checks a port again unless our own running service holds it, and with `--https` ends with an error when Studio does not answer over HTTPS.
- The self-signed certificate is now for this server only and cannot sign other certificates.

### Added

- A rehearsal in GitHub Actions (`cm5-rehearsal.yml`, `tests/cm5_rehearsal/`): SYNWAVE and NEXUSWAVE installed together on an arm64 runner, in a Debian trixie container with systemd, with Node.js 22 apart, HTTPS, signing in, a restart and a second run. It is not the real board.
- `--node` in the installer: the services run with a Node.js of their own when the system's is older, without changing it.
- The installer gives the server its data folder and users file, makes the token of the first administrator on the machine (root only, never printed) and trusts the web proxy only with `--https`.
- `synwave-web` sends the address of the client to the server in `X-Forwarded-For`, which the server believes only with `SYNWAVE_TRUST_PROXY=1`.
- Installer for a compute module (`tools/install_cm5.py`): prints a plan unless `--apply` is given, takes only signed packages, creates no user, leaves the firewall alone, refuses ports of other software and starts nothing unless asked. Not tried on a real machine.
- SYNWAVE-STUDIO over HTTPS (`tools/synwave_web.mjs`, `synwave-web.service`, `config/web.env`): serves the built site and passes `/api` and `/ws` to the server; off until enabled, and on this computer only by default.
- Units and settings of the update agent of SYNWAVE-SERVER (`synwave-update.service`, `synwave-update.path`, `update-agent.env`), and a drop-in with its settings (`update.env`) and state folder for the server; every way of updating is off and no key is shipped. Not tried on a real machine.

### Changed

- README (eight languages) and architecture page brought up to date from the shared sources: the installer's own Node.js, data folder and first administrator, the client address behind the web proxy, the update agent, the compute module installer and Studio over HTTPS, not tried on a real machine.
- The name and e-mail of the author are now in the file headers and in an author section of the README in the eight languages.
- README (eight languages): SYNWAVE-UPDATER added to the related repositories.
- The workflows use the newer pinned versions of the actions they call.
- New tests that check the shipped configuration against the service unit: prefixed and unique keys, a valid unprivileged port, no secret in the shipped file, the unit reads that file and stops without it, absolute start command, no root and the isolation settings.
- New tests of exact limits and strict parsing: port edges 1023, 1024, 65535 and 65536 and text forms that are not a plain port (sign, padding, hex, exponent, NaN, inf, non-ASCII digits), loose or repeated configuration lines, one final newline, LF only, no byte order mark, tab or trailing space, and clean absolute paths and exact switches in the service unit.

## [0.0.1]

- Repository skeleton: Service unit of the server and a configuration file with safe defaults; test.
