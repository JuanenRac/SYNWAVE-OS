#!/usr/bin/env python3
# =============================================================================
# SYNWAVE - tests/dab_rehearsal/operate.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""What an engineer does from Studio or the screen, through the same HTTPS routes: make and change a DAB+ multiplex,
read the meters, listen, and look at the analyzer. "operate.py <https address> make|check|air"."""
import json
import secrets
import ssl
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

URL, STEP = sys.argv[1], sys.argv[2]
CONTEXT = ssl.create_default_context(cafile="/etc/synwave/tls/server.crt")
CONTEXT.minimum_version = ssl.TLSVersion.TLSv1_2
ACCOUNT = Path("/root/engineer.json")
STREAM = "http://127.0.0.1:8999/tone.wav"


def call(path: str, body=None, token: str = "", raw: bool = False):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None if body is None else json.dumps(body).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(URL + path, data=data, headers=headers), context=CONTEXT,
                                    timeout=30) as answer:
            if raw:
                return answer.read(96_000)
            found = json.load(answer)
            return found.get("data", found)
    except urllib.error.HTTPError as error:
        raise SystemExit(f"FAILED: {path}: {error.code} {error.read(600).decode(errors='replace')}") from error


def need(good, what: str) -> None:
    if not good:
        raise SystemExit(f"FAILED: {what}")
    print(f"ok  {what}")


def sign_in() -> str:
    if not ACCOUNT.is_file():
        account = {"user": "engineer", "password": "rehearsal-" + secrets.token_hex(12)}
        first = Path("/etc/synwave/first-admin-token").read_text(encoding="utf-8").strip()
        call("/api/admin/users", {"name": account["user"], "role": "engineer", "password": account["password"]}, first)
        ACCOUNT.write_text(json.dumps(account), encoding="utf-8")
    return call("/api/auth/login", json.loads(ACCOUNT.read_text(encoding="utf-8")))["token"]


def report(token: str) -> dict:
    found = call("/api/stations", token=token)
    if not found["enabled"]:
        raise SystemExit("FAILED: the server has no stations service")
    return found["report"]


def measured(token: str, ident: int) -> None:
    last = None
    for _ in range(90):
        for item in call("/api/stations/levels", token=token)["report"]["stations"]:
            if item["id"] == ident:
                last = item
                if item["levels"]:
                    print(f"ok  level meters of station {ident}: {item['levels']}")
                    return
        time.sleep(1)
    raise SystemExit(f"FAILED: no levels of station {ident}: {last}\n{json.dumps(report(token), indent=1)[:4000]}")


token = sign_in()
if STEP == "air":
    for _ in range(30):
        figures = call("/api/broadcast", token=token)
        link = call("/api/v1/telemetry", token=token).get("supervisor", {})
        if figures["link"] == "ok" and link.get("origin") == "SIMULATED":
            break
        time.sleep(1)
    need(figures["link"] == "ok" and figures["origin"] != "HARDWARE", f"the server reads the figures of synwave-fm: {figures['link']}")
    need(link.get("origin") == "SIMULATED", "the server reads the state of the simulated supervisor")
elif STEP == "make":
    before = report(token)
    need(before["on_air_rf"] is False, "no radio output")
    need(len(before["stations"]) > 0, f"{len(before['stations'])} example stations at the first start")
    # A multiplex of its own, from nothing: the examples are streams of the internet and are not relied on.
    call("/api/stations/setups", {"action": "new"}, token)
    call("/api/stations/ensemble", {"label": "PRUEBA DAB", "short_label": "PRUEBA", "id": "E5F1", "ecc": "E2"}, token)
    call("/api/stations", {"name": "Tono CI", "label": "TONO CI", "url": STREAM, "bitrate_kbps": 96, "loudness": False}, token)
    call("/api/stations", {"name": "Segunda", "label": "SEGUNDA", "url": STREAM, "codec": "dab", "bitrate_kbps": 128}, token)
    ids = [item["id"] for item in report(token)["stations"]]
    need(len(ids) == 2, "a new multiplex with a DAB+ and a DAB service")
    call(f"/api/stations/{ids[0]}", {"bitrate_kbps": 88, "text": "Ensayo de la cadena"}, token)
    call("/api/stations/order", {"ids": ids[::-1]}, token)
    now = report(token)
    need([item["id"] for item in now["stations"]] == ids[::-1] and now["ensemble"]["label"] == "PRUEBA DAB",
         f"edited: order, bit rate and name; {now['capacity']['used']} of {now['capacity']['total']} capacity units")
    call("/api/stations/setups", {"action": "save", "name": "Ensayo"}, token)
    call("/api/stations/setups", {"action": "new"}, token)
    need(report(token)["stations"] == [], "emptied")
    call("/api/stations/setups", {"action": "load", "name": "Ensayo"}, token)
    need(len(report(token)["stations"]) == 2, "saved, emptied and loaded again")
now = report(token)
need(sorted(item["label"] for item in now["stations"]) == ["SEGUNDA", "TONO CI"] and now["ensemble"]["label"] == "PRUEBA DAB",
     "the multiplex is the one that was made")
ident = next(item["id"] for item in now["stations"] if item["label"] == "TONO CI")
measured(token, ident)
need(len(call(f"/api/stations/{ident}/listen", token=token, raw=True)) == 96_000, "the sound of a station reaches the browser")
for _ in range(30):
    if report(token)["chain"]["state"] == "running":
        break
    time.sleep(1)
need(report(token)["chain"]["state"] == "running", "the multiplexer runs")
analyzer = call("/api/v1/analyzer", token=token)
need(analyzer and '"simulated": true' in json.dumps(analyzer), "analyzer answers and says it is simulated")
need(call("/api/v1/analyzer/spectrum", token=token) and call("/api/v1/analyzer/waterfall?rows=60&cols=256", token=token),
     "analyzer spectrum and waterfall")
