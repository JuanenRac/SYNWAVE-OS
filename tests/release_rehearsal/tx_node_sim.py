#!/usr/bin/env python3
# SYNWAVE - tests/release_rehearsal/tx_node_sim.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
"""A SIMULATED NEXUSWAVE transmitter node for the rehearsal: MQTT through mosquitto_pub and mosquitto_sub.

Nothing is measured, nothing drives a transmitter, there is no RF."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import time
import uuid


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", default="1883")
    ap.add_argument("--user")
    ap.add_argument("--password-env", default="NEXUSWAVE_SIM_MQTT_PASSWORD")
    ap.add_argument("--node", default="tx-sim")
    ap.add_argument("--power-control", action="store_true", help="as 'set power_control 1' (off by default)")
    ap.add_argument("--max-w", type=float, default=0.0, help="as 'set max_power_w' (0: not set)")
    ap.add_argument("--period", type=float, default=2.0)
    ap.add_argument("--pub", default="mosquitto_pub")
    ap.add_argument("--sub", default="mosquitto_sub")
    args = ap.parse_args()

    link = ["-h", args.host, "-p", args.port]
    if args.user:
        link += ["-u", args.user, "-P", os.environ.get(args.password_env, "")]
    state = {"mode": "normal", "setpoint": min(300.0, args.max_w) if args.max_w > 0 else 300.0, "stop": False}

    def publish(msg_type: str, payload: dict, **more: str) -> None:
        message = {"schema_version": "0.0.1", "msg_type": msg_type, "msg_id": uuid.uuid4().hex,
                   "timestamp_ms": int(time.time() * 1000), "source": args.node, "payload": payload, **more}
        topic = f"nexuswave/{args.node}/{msg_type.replace('.', '/')}"
        done = subprocess.run([*args.pub.split("|"), *link, "-q", "1", "-t", topic, "-m", json.dumps(message)], check=False)
        if done.returncode != 0:
            print("publishing failed (check the broker)", file=sys.stderr)

    def alarm(code: str, active: bool, severity: str = "warning") -> None:
        publish("node.alarm.event", {"node_id": args.node, "code": code, "severity": severity,
                                     "message": "Simulated: " + code[4:], "active": active})

    def held() -> bool:
        return state["mode"] in ("interlock", "mute", "fault")

    def report() -> None:
        output = 0.0 if held() else state["setpoint"]
        publish("state.heartbeat", {})
        publish("node.capabilities.report", {"node_id": args.node,
                                             "capabilities": ["transmitter.power.set"] if args.power_control else []})
        publish("transmitter.status", {"node_id": args.node, "simulated": True, "metrics": {
            "forward_power_w": output, "reflected_power_w": round(output * 0.01, 1), "swr": 1.2 if output > 1 else 0,
            "pa_temperature_c": 42.0, "exhaust_temperature_c": 33.0, "supply_voltage_v": 48.0,
            "drain_current_a": round(output / 30, 1), "consumption_w": round(output * 1.5 + 20, 1),
            "frequency_mhz": 98.0, "power_setpoint_w": state["setpoint"], "power_max_w": args.max_w,
            "interlock_open": 1 if state["mode"] == "interlock" else 0, "muted": 1 if state["mode"] == "mute" else 0,
            "fault_active": 1 if state["mode"] == "fault" else 0}})

    def answer(order: dict) -> None:
        payload = order.get("payload") or {}
        request = payload.get("request_id")
        if not isinstance(request, str):
            return

        def reply(result: str, reason: str = "") -> None:
            body = {"request_id": request, **({"reason": reason} if reason else {})}
            publish("node.command.result", body, correlation_id=request, result=result)
            print(f"order {payload.get('name')}: {result} {reason}")

        if payload.get("name") != "transmitter.power.set":
            reply("nack", "no_transmitter_adapter")
            return
        wanted = (payload.get("arguments") or {}).get("power_w")
        if not isinstance(wanted, (int, float)) or wanted < 0:
            reply("nack", "invalid_power")
        elif not args.power_control:
            reply("nack", "power_control_off")
        elif args.max_w <= 0:
            reply("nack", "no_node_maximum")
        elif held() and wanted > state["setpoint"]:
            reply("nack", {"interlock": "interlock_open", "mute": "muted", "fault": "fault"}[state["mode"]])
        else:
            limited = wanted > args.max_w
            state["setpoint"] = float(min(wanted, args.max_w))
            reply("ack")
            reply("done", "limited_to_node_maximum" if limited else "simulated")
            report()

    sub = subprocess.Popen([*args.sub.split("|"), *link, "-q", "1", "-t", f"nexuswave/{args.node}/node/command"],
                           stdout=subprocess.PIPE, text=True)

    def orders() -> None:
        for line in sub.stdout:
            try:
                answer(json.loads(line))
            except (ValueError, AttributeError) as error:
                print(f"unreadable order: {error}", file=sys.stderr)

    def keyboard() -> None:
        for line in sys.stdin:
            word = line.strip()
            if word in ("normal", "interlock", "mute", "fault"):
                state["mode"] = word
                report()
            elif word in ("silence", "sound"):
                alarm("sim_silence", word == "silence")
            elif word == "quit":
                state["stop"] = True
                return
            else:
                print("normal | interlock | mute | fault | silence | sound | quit")

    threading.Thread(target=orders, daemon=True).start()
    threading.Thread(target=keyboard, daemon=True).start()
    print(f"SIMULATED node '{args.node}' at {args.host}:{args.port}; power_control="
          f"{1 if args.power_control else 0}, max_power_w={args.max_w:g}")
    try:
        while not state["stop"]:
            report()
            time.sleep(args.period)
    except KeyboardInterrupt:
        pass
    finally:
        sub.terminate()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
