#!/usr/bin/env python3
# =============================================================================
# SYNWAVE - tools/system_cm5.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""System settings of an installed SYNWAVE machine that the installer never applies by itself. Each one is asked for,
printed as a plan unless --apply is given, and has a way back.

    python3 tools/system_cm5.py status
    sudo python3 tools/system_cm5.py users on|off --apply
    sudo python3 tools/system_cm5.py firewall try --allow-from 192.168.1.0/24 --apply     # undone by itself ...
    sudo python3 tools/system_cm5.py firewall confirm --apply                              # ... unless confirmed
    sudo python3 tools/system_cm5.py firewall off --apply
    sudo python3 tools/system_cm5.py vpn on --endpoint <public name> --apply
    sudo python3 tools/system_cm5.py vpn add phone --out phone.conf --apply
    sudo python3 tools/system_cm5.py vpn remove phone --apply
    sudo python3 tools/system_cm5.py vpn off --apply
    sudo python3 tools/system_cm5.py time on --apply
    sudo python3 tools/system_cm5.py time off --apply

Nothing here enables RF.
"""
from __future__ import annotations

import argparse
import base64
import ipaddress
import json
import os
import re
import secrets
import shutil
import subprocess
import sys

import install_cm5
from install_cm5 import Installer, Refused

MARK = "# Written by SYNWAVE (tools/system_cm5.py).\n"
# (unit, fixed user, extra lines of its drop-in)
USERS = (
    ("synwave-server.service", "synwave-server", ("StateDirectoryMode=0700", "UMask=0077")),
    ("synwave-web.service", "synwave-web", ()),
)
HARDENING = ("PrivateDevices=yes", "CapabilityBoundingSet=", "RestrictSUIDSGID=yes")
STATE = "var/lib/synwave"
PRIVATE_STATE = "var/lib/private/synwave"
FIREWALL = "etc/synwave/firewall.nft"
TRIAL = "etc/synwave/firewall.trial.nft"
FIREWALL_UNIT = "etc/systemd/system/synwave-firewall.service"
REVERT = "synwave-firewall-revert"
INTERFACE = "wg-synwave"
VPN_STATE = "etc/wireguard/synwave-vpn.json"
VPN_CONF = f"etc/wireguard/{INTERFACE}.conf"
VPN_RULES = f"etc/wireguard/{INTERFACE}.nft"
VPN_UNIT = f"wg-quick@{INTERFACE}.service"
VPN_PORT = 51820
VPN_DEVICES = 16
CHRONY = "etc/chrony/conf.d/synwave.conf"
TIME_SERVERS = ("time.cloudflare.com", "nts.netnod.se", "ptbtime1.ptb.de")


def machine(root: str) -> Installer:
    options = install_cm5.parser().parse_args(["--packages", ".", "--public-host", "-", "--public-key", "-", "--root", root])
    return Installer(options)


def need_root(installer: Installer) -> None:
    if installer.live and os.geteuid() != 0:
        raise Refused("--apply needs root")


def need_tools(installer: Installer, *tools: str) -> None:
    missing = [tool for tool in tools if installer.live and shutil.which(tool) is None]
    if missing:
        raise Refused(f"{', '.join(missing)} is needed: install its package first (apt install nftables wireguard-tools chrony)")


def quiet(installer: Installer, command: list[str]) -> bool:
    """A command whose failure is an answer, not an error. In a staging tree nothing runs and the answer is no."""
    return installer.live and install_cm5.run(command).returncode == 0


def web_port(installer: Installer) -> int:
    value = installer.web_setting("SYNWAVE_WEB_PORT") or ""
    return int(value) if value.isdecimal() else install_cm5.HTTPS_PORT


# -------------------------------------------------------------------- fixed users
def drop_in(unit: str) -> str:
    return f"etc/systemd/system/{unit}.d/user.conf"


def fixed_users(installer: Installer) -> bool:
    return installer.at(drop_in(USERS[0][0])).is_file()


def running(installer: Installer) -> list[str]:
    return [unit for unit, _, _ in USERS if quiet(installer, ["systemctl", "is-active", "--quiet", unit])]


def start_again(installer: Installer, units: list[str]) -> None:
    installer.command(["systemctl", "daemon-reload"])
    for unit in units:
        installer.restart(unit)
    if "synwave-server.service" in units:
        version = installer.installed().get("server", {}).get("version", "")
        if not installer.healthy(version):
            raise Refused("the server does not answer")


def own(installer: Installer, user: str) -> None:
    folder = installer.at(STATE)
    if not installer.live or not folder.is_dir():
        return
    install_cm5.state_files(folder)  # refuses links, so that no owner changes outside the folder
    for where, folders, files in os.walk(folder):
        for name in ["."] + folders + files:
            path = os.path.join(where, name)
            # The history is not looked at above: a link there would give away what it points at.
            if name != "." and os.path.islink(path):
                continue
            shutil.chown(path, user, user)
    os.chmod(folder, 0o700)


def users_on(installer: Installer, apply: bool) -> list[str]:
    if not installer.at("etc/systemd/system/synwave-server.service").is_file():
        raise Refused("SYNWAVE is not installed here")
    if fixed_users(installer):
        raise Refused("the services already have their fixed users")
    link, private = installer.at(STATE), installer.at(PRIVATE_STATE)
    move = link.is_symlink()
    if move and link.resolve() != private.resolve():
        raise Refused(f"/{STATE} is a link to somewhere unexpected")
    lines = [f"create the system user {user} (no password, no shell) if it is not there" for _, user, _ in USERS]
    if move:
        lines.append(f"move the state of the server from /{PRIVATE_STATE} to /{STATE}, for synwave-server alone (0700)")
    lines += [f"write /{drop_in(unit)}" for unit, _, _ in USERS]
    lines.append("restart the services that are running; anything that fails puts the previous users back")
    lines.append("way back: system_cm5.py users off --apply")
    if not apply:
        return lines
    need_root(installer)
    for _, user, _ in USERS:
        if not quiet(installer, ["id", "-u", user]):
            installer.command(["useradd", "--system", "--user-group", "--no-create-home", "--home-dir", "/nonexistent",
                               "--shell", "/usr/sbin/nologin", user])
    units = running(installer)
    for unit in units:
        installer.command(["systemctl", "stop", unit])
    try:
        if move:
            link.unlink()
            private.rename(link)
        own(installer, USERS[0][1])
        for unit, user, extra in USERS:
            body = "\n".join(("[Service]", "DynamicUser=no", f"User={user}", f"Group={user}", *extra, *HARDENING))
            installer.write(installer.at(drop_in(unit)), (MARK + body + "\n").encode(), 0o644)
        start_again(installer, units)
    except (Refused, OSError) as error:
        users_off(installer, True, units)
        raise Refused(f"{error}; the previous users are back") from error
    return lines


def users_off(installer: Installer, apply: bool, units: list[str] | None = None) -> list[str]:
    present = [unit for unit, _, _ in USERS if installer.at(drop_in(unit)).is_file()]
    if not present and units is None:
        raise Refused("the services have no fixed users")
    lines = [f"remove /{drop_in(unit)}" for unit in present]
    lines.append("restart the services that are running: systemd gives the state back to its dynamic user")
    lines.append("remove the users synwave-server and synwave-web")
    if not apply:
        return lines
    need_root(installer)
    units = running(installer) if units is None else units
    for unit in units:
        installer.command(["systemctl", "stop", unit])
    for unit in present:
        path = installer.at(drop_in(unit))
        path.unlink()
        # The folder of the web unit holds nothing else.
        if not any(path.parent.iterdir()):
            path.parent.rmdir()
    installer.command(["systemctl", "daemon-reload"])
    # A user of that name left behind would be taken as the dynamic one.
    remove_users(installer)
    start_again(installer, units)
    return lines


def remove_users(installer: Installer) -> None:
    for _, user, _ in USERS:
        if not installer.live or quiet(installer, ["id", "-u", user]):
            installer.command(["userdel", user])


# -------------------------------------------------------------------- firewall
def networks(values: list[str]) -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    found = []
    for value in values:
        try:
            found.append(ipaddress.ip_network(value, strict=False))
        except ValueError as error:
            raise Refused(f"{value} is not an address or a network (192.168.1.0/24)") from error
    return found


def from_networks(port: int, allowed: list, verb: str) -> list[str]:
    """One rule per address family: with "accept" the listed ones get in, with "drop" all others are turned away."""
    rules = []
    for version, family, field in ((4, "ipv4", "ip saddr"), (6, "ipv6", "ip6 saddr")):
        listed = ", ".join(str(net) for net in allowed if net.version == version)
        if verb == "accept" and listed:
            rules.append(f"{field} {{ {listed} }} tcp dport {port} accept")
        elif verb == "drop":
            where = f" {field} != {{ {listed} }}" if listed else ""
            rules.append(f"meta nfproto {family}{where} tcp dport {port} drop")
    return rules


def discovery_port(installer: Installer) -> int | None:
    """The UDP port the apps find the server on, or None while discovery is off. As the server decides it: on unless
    SYNWAVE_DISCOVERY says otherwise, and what an administrator chose in Studio wins over the settings file."""
    def read(relative: str) -> str:
        try:
            return installer.at(relative).read_text(encoding="utf-8")
        except OSError:
            return ""

    settings = dict(re.findall(r"^(SYNWAVE_[A-Z_]+)=(.*)$", read("etc/synwave/synwave.env"), flags=re.MULTILINE))
    on = settings.get("SYNWAVE_DISCOVERY", "").strip() in ("", "1")
    saved = read(f"{STATE}/data/pairing.json")
    if saved:
        try:
            chosen = json.loads(saved).get("discovery", on)
        except (ValueError, AttributeError):
            chosen = False  # a file the server cannot use leaves discovery off
        on = chosen if isinstance(chosen, bool) else False
    port = settings.get("SYNWAVE_DISCOVERY_PORT", "").strip() or "18546"
    return int(port) if on and port.isdecimal() and 1 <= int(port) <= 65535 else None


def ruleset(installer: Installer, options: argparse.Namespace) -> str:
    """The rules of SYNWAVE in a table of its own. By default they only guard the ports of SYNWAVE and leave the rest of
    the machine as it is; --closed turns away everything that is not listed."""
    port = web_port(installer)
    allowed = networks(options.allow_from)
    if not allowed:
        raise Refused("--allow-from names who may open Studio, for example --allow-from 192.168.1.0/24")
    tunnel = f'iifname "{INTERFACE}" tcp dport {port} accept'
    if not options.closed:
        if options.ssh_from or options.keep_open or options.no_ssh:
            raise Refused("--ssh-from, --no-ssh and --keep-open belong to --closed: without it no other port is touched")
        policy, rules = "accept", ['iifname "lo" accept', tunnel, f"tcp dport {install_cm5.SERVER_PORT} drop",
                                   *from_networks(port, allowed, "drop")]
    else:
        ssh = networks(options.ssh_from)
        if bool(ssh) == options.no_ssh:
            raise Refused("--closed needs --ssh-from (who may still reach SSH) or --no-ssh")
        client = os.environ.get("SSH_CONNECTION", "").split(" ")[0]
        if client and ssh and not any(ipaddress.ip_address(client.split("%")[0]) in net for net in ssh):
            raise Refused(f"you are connected from {client}, which --ssh-from does not include")
        policy = "drop"
        rules = ['iifname "lo" accept', tunnel, f'iifname "{INTERFACE}" drop', "ct state established,related accept",
                 "ct state invalid drop", "meta l4proto { icmp, ipv6-icmp } accept", "udp dport { 68, 546, 5353 } accept",
                 *from_networks(port, allowed, "accept"), *from_networks(options.ssh_port, ssh, "accept")]
        state = vpn_state(installer)
        if state and state["enabled"]:
            rules.append(f"udp dport {state['port']} accept")
        for item in options.keep_open:
            match = re.fullmatch(r"([0-9]{1,5})/(tcp|udp)", item)
            if not match or not 1 <= int(match.group(1)) <= 65535:
                raise Refused(f"--keep-open takes a port as 8883/tcp, not {item}")
            rules.append(f"{match.group(2)} dport {match.group(1)} accept")
    found = discovery_port(installer)
    if found is not None:
        # The server answers over IPv4 only.
        local = ", ".join(str(net) for net in allowed if net.version == 4)
        if options.closed and local:
            rules.append(f"ip saddr {{ {local} }} udp dport {found} accept")
        elif not options.closed:
            where = f" ip saddr != {{ {local} }}" if local else ""
            rules.append(f"meta nfproto ipv4{where} udp dport {found} drop")
    body = "".join(f"        {rule}\n" for rule in rules)
    return (f"{MARK}table inet synwave\ndelete table inet synwave\ntable inet synwave {{\n    chain input {{\n"
            f"        type filter hook input priority filter; policy {policy};\n{body}    }}\n}}\n")


def firewall_try(installer: Installer, options: argparse.Namespace) -> list[str]:
    if not 15 <= options.seconds <= 3600:
        raise Refused("--seconds must be between 15 and 3600")
    text = ruleset(installer, options)
    lines = ["rules to try (table inet synwave; other tables are not touched):", *text.splitlines()[3:]]
    if options.closed:
        lines.append("everything else that comes in is turned away, also other software of this machine (--keep-open)")
    lines.append(f"they are undone by themselves after {options.seconds} seconds, or by a restart, unless you run "
                 "'firewall confirm --apply' first: open a new SSH session and Studio before confirming")
    if not options.apply:
        return lines
    need_root(installer)
    need_tools(installer, "nft", "systemd-run")
    installer.write(installer.at(TRIAL), text.encode(), 0o644)
    forget_timer(installer)
    back = (f"if [ -f /{FIREWALL} ]; then nft -f /{FIREWALL}; else nft delete table inet synwave; fi; rm -f /{TRIAL}")
    # The way back is in place before the rules are.
    installer.command(["systemd-run", "--collect", f"--unit={REVERT}", f"--on-active={options.seconds}",
                       "--timer-property=AccuracySec=1s", "/bin/sh", "-c", back])
    installer.command(["nft", "-f", str(installer.at(TRIAL))])
    return lines


def forget_timer(installer: Installer) -> None:
    for unit in (f"{REVERT}.timer", f"{REVERT}.service"):
        quiet(installer, ["systemctl", "stop", unit])
        quiet(installer, ["systemctl", "reset-failed", unit])


def firewall_confirm(installer: Installer, apply: bool) -> list[str]:
    trial = installer.at(TRIAL)
    if not trial.is_file() or installer.live and not quiet(installer, ["systemctl", "is-active", "--quiet", f"{REVERT}.timer"]):
        raise Refused("there are no rules on trial (the time is over?): run 'firewall try' again")
    lines = [f"keep the rules on trial in /{FIREWALL} and load them at every start (synwave-firewall.service)",
             "way back: system_cm5.py firewall off --apply"]
    if not apply:
        return lines
    need_root(installer)
    forget_timer(installer)
    os.replace(trial, installer.at(FIREWALL))
    nft = shutil.which("nft") or "/usr/sbin/nft"
    unit = (f"{MARK}[Unit]\nDescription=SYNWAVE firewall\nAfter=nftables.service\n\n[Service]\nType=oneshot\n"
            f"RemainAfterExit=yes\nExecStart={nft} -f /{FIREWALL}\nExecStop=-{nft} delete table inet synwave\n\n"
            "[Install]\nWantedBy=multi-user.target\n")
    installer.write(installer.at(FIREWALL_UNIT), unit.encode(), 0o644)
    installer.command(["systemctl", "daemon-reload"])
    installer.command(["systemctl", "enable", "synwave-firewall.service"])
    installer.restart("synwave-firewall.service")
    return lines


def firewall_off(installer: Installer, apply: bool) -> list[str]:
    lines = ["remove the table inet synwave, its service and its files; other tables are not touched"]
    if not apply:
        return lines
    need_root(installer)
    forget_timer(installer)
    if installer.at(FIREWALL_UNIT).is_file():
        installer.command(["systemctl", "disable", "--now", "synwave-firewall.service"])
    quiet(installer, ["nft", "delete", "table", "inet", "synwave"])
    for place in (FIREWALL_UNIT, FIREWALL, TRIAL):
        installer.at(place).unlink(missing_ok=True)
    installer.command(["systemctl", "daemon-reload"])
    return lines


# -------------------------------------------------------------------- VPN
def key_pair() -> tuple[str, str]:
    """A WireGuard (X25519) private and public key, made by openssl."""
    made = install_cm5.run(["openssl", "genpkey", "-algorithm", "x25519", "-outform", "DER"])
    if made.returncode != 0 or len(made.stdout) < 32:
        raise Refused("openssl could not make a key")
    private = made.stdout[-32:]
    return base64.b64encode(private).decode("ascii"), public_of(private)


def public_of(private: bytes) -> str:
    done = subprocess.run(["openssl", "pkey", "-inform", "DER", "-pubout", "-outform", "DER"], capture_output=True,
                                      check=False, input=bytes.fromhex("302e020100300506032b656e04220420") + private)
    if done.returncode != 0:
        raise Refused("openssl could not read a key")
    return base64.b64encode(done.stdout[-32:]).decode("ascii")


def vpn_state(installer: Installer) -> dict | None:
    try:
        return json.loads(installer.at(VPN_STATE).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        raise Refused(f"/{VPN_STATE} cannot be read (it needs sudo)") from error


def vpn_address(state: dict, host: int) -> str:
    return str(ipaddress.ip_network(state["network"])[host])


def vpn_write(installer: Installer, state: dict) -> None:
    """The state, the interface file of wg-quick and the rules that hold while the interface is up."""
    port = web_port(installer)
    installer.write(installer.at(VPN_STATE), json.dumps(state).encode(), 0o600)
    rules = installer.at(VPN_RULES)
    text = [f"{MARK}[Interface]", f"Address = {vpn_address(state, 1)}/24", f"ListenPort = {state['port']}",
            f"PrivateKey = {state['private']}", f"PostUp = nft -f /{VPN_RULES}", "PostDown = nft delete table inet synwave_vpn"]
    for name, device in sorted(state["devices"].items()):
        text += ["", f"# {name}", "[Peer]", f"PublicKey = {device['public']}", f"PresharedKey = {device['shared']}",
                 f"AllowedIPs = {vpn_address(state, device['host'])}/32"]
    installer.write(installer.at(VPN_CONF), ("\n".join(text) + "\n").encode(), 0o600)
    # A device reaches Studio and nothing else of this machine or behind it.
    installer.write(rules, (
        f"{MARK}table inet synwave_vpn\ndelete table inet synwave_vpn\ntable inet synwave_vpn {{\n"
        "    chain input {\n        type filter hook input priority filter - 5; policy accept;\n"
        f'        iifname "{INTERFACE}" tcp dport {port} accept\n'
        f'        iifname "{INTERFACE}" meta l4proto {{ icmp, ipv6-icmp }} accept\n'
        f'        iifname "{INTERFACE}" drop\n    }}\n'
        "    chain forward {\n        type filter hook forward priority filter - 5; policy accept;\n"
        f'        iifname "{INTERFACE}" drop\n        oifname "{INTERFACE}" drop\n    }}\n}}\n').encode(), 0o600)


def vpn_origin(installer: Installer, state: dict, add: bool) -> None:
    """Studio opened through the tunnel has its own origin, which the server has to accept."""
    path = installer.at("etc/synwave/synwave.env")
    if not path.is_file():
        return
    origin = f"https://{vpn_address(state, 1)}:{web_port(installer)}"
    text = path.read_text(encoding="utf-8")
    found = re.search(r"^SYNWAVE_ALLOWED_ORIGINS=(.*)$", text, flags=re.MULTILINE)
    if not found:
        return
    origins = [item.strip() for item in found.group(1).split(",") if item.strip() and item.strip() != origin]
    if add:
        origins.append(origin)
    changed = text[:found.start(1)] + ",".join(origins) + text[found.end(1):]
    if changed != text:
        installer.write(path, changed.encode(), 0o644)
        if quiet(installer, ["systemctl", "is-active", "--quiet", "synwave-server.service"]):
            installer.restart("synwave-server.service")


def vpn_on(installer: Installer, endpoint: str | None, port: int, apply: bool) -> list[str]:
    state = vpn_state(installer)
    if state and state["enabled"]:
        raise Refused("the VPN is already on")
    endpoint = endpoint or (state or {}).get("endpoint")
    if not endpoint or not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", endpoint):
        raise Refused("--endpoint is the public name or address the devices connect to")
    if not 1024 <= port <= 65535:
        raise Refused("--port must be between 1024 and 65535")
    network = state["network"] if state else f"10.{secrets.randbelow(200) + 40}.{secrets.randbelow(256)}.0/24"
    lines = [f"WireGuard interface {INTERFACE} on {port}/udp, network {network}; devices reach Studio (port {web_port(installer)}) only",
             f"write /{VPN_CONF} and start {VPN_UNIT} now and at every start",
             f"outside this machine: forward only {port}/udp of your router to it",
             "way back: system_cm5.py vpn off --apply"]
    if (installer.web_setting("SYNWAVE_WEB_HOST") or "127.0.0.1").startswith("127."):
        lines.append("note: Studio listens on this computer only: install with --https --https-bind 0.0.0.0 to reach it")
    if installer.at(FIREWALL).is_file() and "policy drop" in installer.at(FIREWALL).read_text(encoding="utf-8"):
        lines.append("note: the closed firewall is on: run 'firewall try' and 'confirm' again to open the port of the VPN")
    if not apply:
        return lines
    need_root(installer)
    need_tools(installer, "wg", "wg-quick", "nft", "openssl")
    if not state:
        private, public = key_pair()
        state = {"network": network, "private": private, "public": public, "devices": {}}
    state.update(enabled=True, endpoint=endpoint, port=port)
    vpn_write(installer, state)
    try:
        installer.command(["systemctl", "enable", VPN_UNIT])
        installer.restart(VPN_UNIT)
    except Refused:
        vpn_off(installer, False, True)
        raise
    vpn_origin(installer, state, True)
    return lines


def vpn_off(installer: Installer, forget: bool, apply: bool) -> list[str]:
    state = vpn_state(installer)
    if not state:
        raise Refused("the VPN was never switched on")
    lines = [f"stop and disable {VPN_UNIT}"]
    lines.append("remove its keys and every device" if forget else "keep its keys and devices for a later 'vpn on' (--forget removes them)")
    if not apply:
        return lines
    need_root(installer)
    quiet(installer, ["systemctl", "disable", "--now", VPN_UNIT])
    vpn_origin(installer, state, False)
    if forget:
        for place in (VPN_STATE, VPN_CONF, VPN_RULES):
            installer.at(place).unlink(missing_ok=True)
    else:
        state["enabled"] = False
        installer.write(installer.at(VPN_STATE), json.dumps(state).encode(), 0o600)
    return lines


def vpn_add(installer: Installer, name: str, out: str | None, public: str | None, apply: bool) -> list[str]:
    state = vpn_state(installer)
    if not state or not state["enabled"]:
        raise Refused("switch the VPN on first (vpn on)")
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,32}", name) or name in state["devices"]:
        raise Refused("the name of a device is new, up to 32 letters, digits, dots, hyphens or underscores")
    if len(state["devices"]) >= VPN_DEVICES:
        raise Refused(f"there are {VPN_DEVICES} devices already")
    if public and not re.fullmatch(r"[A-Za-z0-9+/]{43}=", public):
        raise Refused("--public-key is the WireGuard public key of the device")
    if not out or os.path.lexists(out):
        raise Refused("--out names a new file for the settings of the device")
    used = {device["host"] for device in state["devices"].values()}
    host = next(number for number in range(2, 255) if number not in used)
    lines = [f"add the device {name} at {vpn_address(state, host)}", f"write its settings to {out} (readable by you alone)"]
    if not public:
        lines.append("the file holds its private key: import it in the device and delete it "
                     "(better: make the key in the device and give --public-key)")
    if not apply:
        return lines
    need_root(installer)
    private = "<the private key of the device>"
    if not public:
        private, public = key_pair()
    shared = base64.b64encode(secrets.token_bytes(32)).decode("ascii")
    text = (f"[Interface]\nPrivateKey = {private}\nAddress = {vpn_address(state, host)}/32\n\n[Peer]\nPublicKey = {state['public']}\n"
            f"PresharedKey = {shared}\nEndpoint = {state['endpoint']}:{state['port']}\nAllowedIPs = {vpn_address(state, 1)}/32\n"
            "PersistentKeepalive = 25\n")
    with open(os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="ascii") as handle:
        handle.write(text)
    owner = os.environ.get("SUDO_UID"), os.environ.get("SUDO_GID")
    if installer.live and all(value and value.isdecimal() for value in owner):
        os.chown(out, int(owner[0]), int(owner[1]))
    state["devices"][name] = {"public": public, "shared": shared, "host": host}
    vpn_write(installer, state)
    installer.restart(VPN_UNIT)
    lines.append(f"Studio through the VPN: https://{vpn_address(state, 1)}:{web_port(installer)}")
    return lines


def vpn_remove(installer: Installer, name: str, apply: bool) -> list[str]:
    state = vpn_state(installer)
    if not state or name not in state["devices"]:
        raise Refused(f"there is no device {name}")
    lines = [f"remove the device {name}: it cannot connect any more"]
    if not apply:
        return lines
    need_root(installer)
    del state["devices"][name]
    vpn_write(installer, state)
    if state["enabled"]:
        installer.restart(VPN_UNIT)
    return lines


# -------------------------------------------------------------------- time
def time_on(installer: Installer, servers: list[str], nts: bool, apply: bool) -> list[str]:
    servers = servers or list(TIME_SERVERS)
    for server in servers:
        if not re.fullmatch(r"[A-Za-z0-9.:-]{1,253}", server):
            raise Refused(f"{server} is not a host name or address")
    if not installer.at("etc/chrony").is_dir():
        raise Refused("chrony is needed: sudo apt install chrony")
    text = MARK + "".join(f"server {server} iburst{' nts' if nts else ''}\n" for server in servers)
    lines = [f"write /{CHRONY} with {', '.join(servers)} ({'NTS' if nts else 'plain NTP'}); the sources of the system stay",
             "restart chrony", "way back: system_cm5.py time off --apply"]
    if not apply:
        return lines
    need_root(installer)
    installer.write(installer.at(CHRONY), text.encode(), 0o644)
    try:
        installer.restart("chrony.service")
    except Refused:
        time_off(installer, True)
        raise
    return lines


def time_off(installer: Installer, apply: bool) -> list[str]:
    if not installer.at(CHRONY).is_file():
        raise Refused("SYNWAVE added no time sources here")
    lines = [f"remove /{CHRONY} and restart chrony"]
    if not apply:
        return lines
    need_root(installer)
    installer.at(CHRONY).unlink()
    installer.restart("chrony.service")
    return lines


# -------------------------------------------------------------------- all
def status(installer: Installer) -> list[str]:
    firewall = installer.at(FIREWALL)
    mode = "off"
    if firewall.is_file():
        mode = "closed" if "policy drop" in firewall.read_text(encoding="utf-8") else "ports of SYNWAVE only"
    try:
        state = vpn_state(installer)
        vpn = "off" if not state or not state["enabled"] else (
            f"on, port {state['port']}/udp, devices: {', '.join(sorted(state['devices'])) or 'none'}")
    except Refused:
        vpn = "unknown without sudo"
    return [f"fixed users: {'on' if fixed_users(installer) else 'off (dynamic users)'}",
            f"firewall: {mode}{', new rules on trial' if installer.at(TRIAL).is_file() else ''}",
            f"VPN: {vpn}", f"time sources of SYNWAVE: {'on' if installer.at(CHRONY).is_file() else 'off'}"]


def remove_all(installer: Installer, purge: bool, apply: bool) -> list[str]:
    """What an uninstall takes away of the above."""
    lines = []
    if installer.at(FIREWALL).is_file() or installer.at(TRIAL).is_file():
        lines += firewall_off(installer, apply)
    state = vpn_state(installer)
    if state and (state["enabled"] or purge):
        lines += vpn_off(installer, purge, apply)
    if installer.at(CHRONY).is_file():
        lines += time_off(installer, apply)
    for unit, _, _ in USERS:
        path = installer.at(drop_in(unit))
        if path.is_file():
            lines.append(f"remove /{drop_in(unit)}")
            if apply:
                path.unlink()
                if not any(path.parent.iterdir()):
                    path.parent.rmdir()
    return lines


def parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--apply", action="store_true", help="do it; without it only the plan is printed")
    common.add_argument("--root", default="/", help="work on this folder instead of the system and run no system command")
    p = argparse.ArgumentParser(description="Optional system settings of an installed SYNWAVE machine.")
    areas = p.add_subparsers(dest="area", required=True)
    areas.add_parser("status", parents=[common], help="what is on")
    users = areas.add_parser("users", help="fixed users for the services").add_subparsers(dest="action", required=True)
    for action in ("on", "off"):
        users.add_parser(action, parents=[common])
    firewall = areas.add_parser("firewall", help="nftables rules").add_subparsers(dest="action", required=True)
    trial = firewall.add_parser("try", parents=[common], help="load rules that undo themselves unless confirmed")
    trial.add_argument("--allow-from", action="append", default=[], help="address or network that may open Studio")
    trial.add_argument("--closed", action="store_true", help="turn away everything that is not listed, not only the ports of SYNWAVE")
    trial.add_argument("--ssh-from", action="append", default=[], help="with --closed: who may still reach SSH")
    trial.add_argument("--ssh-port", type=int, default=22)
    trial.add_argument("--no-ssh", action="store_true", help="with --closed: no SSH from the network at all")
    trial.add_argument("--keep-open", action="append", default=[], help="with --closed: another port, as 8883/tcp")
    trial.add_argument("--seconds", type=int, default=180, help="time to confirm (default 180)")
    for action in ("confirm", "off"):
        firewall.add_parser(action, parents=[common])
    vpn = areas.add_parser("vpn", help="WireGuard").add_subparsers(dest="action", required=True)
    on = vpn.add_parser("on", parents=[common])
    on.add_argument("--endpoint")
    on.add_argument("--port", type=int, default=VPN_PORT)
    off = vpn.add_parser("off", parents=[common])
    off.add_argument("--forget", action="store_true", help="also remove the keys and the devices")
    add = vpn.add_parser("add", parents=[common])
    add.add_argument("name")
    add.add_argument("--out")
    add.add_argument("--public-key")
    vpn.add_parser("remove", parents=[common]).add_argument("name")
    clock = areas.add_parser("time", help="time sources of chrony").add_subparsers(dest="action", required=True)
    clock_on = clock.add_parser("on", parents=[common])
    clock_on.add_argument("--server", action="append", default=[])
    clock_on.add_argument("--no-nts", action="store_true", help="plain NTP, for a server of your own network")
    clock.add_parser("off", parents=[common])
    return p


def act(installer: Installer, o: argparse.Namespace) -> list[str]:
    if o.area == "status":
        return status(installer)
    if o.area == "users":
        return (users_on if o.action == "on" else users_off)(installer, o.apply)
    if o.area == "firewall":
        if o.action == "try":
            return firewall_try(installer, o)
        return (firewall_confirm if o.action == "confirm" else firewall_off)(installer, o.apply)
    if o.area == "vpn":
        if o.action == "on":
            return vpn_on(installer, o.endpoint, o.port, o.apply)
        if o.action == "off":
            return vpn_off(installer, o.forget, o.apply)
        if o.action == "add":
            return vpn_add(installer, o.name, o.out, o.public_key, o.apply)
        return vpn_remove(installer, o.name, o.apply)
    return time_on(installer, o.server, not o.no_nts, o.apply) if o.action == "on" else time_off(installer, o.apply)


def main(arguments: list[str] | None = None) -> int:
    o = parser().parse_args(arguments)
    try:
        for line in act(machine(o.root), o):
            print(f"[synwave] {line}")
    except (Refused, OSError) as error:
        print(f"[synwave] ERROR: {error}", file=sys.stderr)
        return 1
    if o.area != "status" and not o.apply:
        print("[synwave] plan only: nothing was changed (--apply does it)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
