# SYNWAVE - tests/cm5_rehearsal/neighbours.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
"""Stands for the other software of the machine: holds the ports it listens on."""
import signal
import socket

PORTS = (80, 443, 1883, 8443, 18080, 18081, 18090, 18883)

held = []
for port in PORTS:
    listener = socket.socket()
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("0.0.0.0", port))
    listener.listen()
    held.append(listener)
signal.pause()
