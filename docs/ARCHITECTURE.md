# SYNWAVE-OS architecture

The Linux image of the compute module, with its services, updates and recovery.

It installs the services of the other repositories. The base distribution has not been chosen.

Flow: Base image (to be chosen) -> SYNWAVE-OS (services and config) -> Compute module (first boot).

## Today

A service unit for the server, a configuration file with safe defaults and a test of both.

The units and the settings of the update agent of SYNWAVE-SERVER (`systemd/synwave-update.service` and `.path`, `config/update-agent.env`), and what the server needs for it (`systemd/synwave-server.service.d/update.conf`, `config/update.env`), off by default. To use them: copy `dist/update-agent.mjs` of the server package to `/opt/synwave/update-agent/`, the two update settings files to `/etc/synwave/`, the units and the drop-in folder to `/etc/systemd/system/`, enable the agent service and path, then set the public key in both files and the switches. Not tried on a real machine.

![Architecture](../images/architecture.svg)
