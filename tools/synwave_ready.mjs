// =============================================================================
// SYNWAVE - tools/synwave_ready.mjs
// Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
// GPL-3.0-or-later - see LICENSE
// =============================================================================
// Loaded beside the server and the web front (NODE_OPTIONS in their units): tells
// systemd "ready" when the program answers, not when the process exists, and then
// feeds its watchdog while it keeps answering. Does nothing outside systemd.
import { execFile } from "node:child_process";
import { request } from "node:http";
import { connect } from "node:net";

const env = process.env;
const local = (host) => (!host || host === "0.0.0.0" ? "127.0.0.1" : host === "::" ? "::1" : host);

/** The server answers its health request. */
function serverAnswers(done) {
  const options = { host: local(env.SYNWAVE_HOST), port: Number(env.SYNWAVE_PORT || 8470), path: "/api/health", timeout: 2000 };
  const call = request(options, (response) => {
    response.resume();
    done(response.statusCode === 200);
  });
  call.on("timeout", () => call.destroy());
  call.on("error", () => done(false));
  call.end();
}

/** The web front takes connections; whether the server behind it works is the server's own matter. */
function webListens(done) {
  const socket = connect({ host: local(env.SYNWAVE_WEB_HOST), port: Number(env.SYNWAVE_WEB_PORT || 8471) });
  socket.setTimeout(2000, () => socket.destroy());
  socket.once("connect", () => {
    done(true);
    socket.destroy();
  });
  socket.once("error", () => done(false));
}

const probe = { server: serverAnswers, web: webListens }[env.SYNWAVE_READY];
if (probe && env.NOTIFY_SOCKET) {
  const watchdog = Number(env.WATCHDOG_USEC || 0) / 1000;
  let ready = false;
  const next = (delay) => setTimeout(look, delay).unref();
  const notify = (argument, after) => execFile("systemd-notify", [argument], (error) => after(!error));
  function look() {
    probe((good) => {
      if (!good) return next(ready ? 2000 : 250);
      notify(ready ? "WATCHDOG=1" : "--ready", (sent) => {
        ready ||= sent;
        if (!ready) return next(1000);
        if (watchdog > 0) next(Math.max(1000, watchdog / 3));
      });
    });
  }
  next(100);
}
