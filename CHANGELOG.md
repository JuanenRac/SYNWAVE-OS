# Changelog

All notable changes to this project are documented here.

## [Unreleased]

### Changed

- The name and e-mail of the author are now in the file headers and in an author section of the README in the eight languages.
- README (eight languages): SYNWAVE-UPDATER added to the related repositories.
- The workflows use the newer pinned versions of the actions they call.
- New tests that check the shipped configuration against the service unit: prefixed and unique keys, a valid unprivileged port, no secret in the shipped file, the unit reads that file and stops without it, absolute start command, no root and the isolation settings.

## [0.0.1]

- Repository skeleton: Service unit of the server and a configuration file with safe defaults; test.
