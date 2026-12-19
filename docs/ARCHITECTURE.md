# SYNWAVE-OS architecture

The Linux image of the compute module, with its services, updates and recovery.

It installs the services of the other repositories. The base distribution has not been chosen.

Flow: Base image (to be chosen) -> SYNWAVE-OS (services and config) -> Compute module (first boot).

## Today

A service unit for the server, a configuration file with safe defaults and a test of both.

![Architecture](../images/architecture.svg)
