#!/usr/bin/env node
// =============================================================================
// SYNWAVE - tools/synwave_web.mjs
// Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
// GPL-3.0-or-later - see LICENSE
// =============================================================================
// SYNWAVE-STUDIO over HTTPS: the built site, and /api and /ws passed to the
// server of this computer, so that both share one origin. No dependencies.
// Settings come from the environment (config/web.env); the defaults listen on
// this computer only.
import { readFile, realpath, stat } from "node:fs/promises";
import { readFileSync } from "node:fs";
import { request as httpRequest } from "node:http";
import { createServer } from "node:https";
import { extname, join, sep } from "node:path";

const LOOPBACK = new Set(["127.0.0.1", "localhost", "[::1]"]);
const TYPES = {
  ".css": "text/css; charset=utf-8",
  ".html": "text/html; charset=utf-8",
  ".ico": "image/x-icon",
  ".js": "text/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".png": "image/png",
  ".svg": "image/svg+xml",
  ".woff2": "font/woff2",
};
const PROTECTION = {
  "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
  "Referrer-Policy": "no-referrer",
  "X-Content-Type-Options": "nosniff",
  "X-Frame-Options": "DENY",
};
const HOP = new Set(["connection", "keep-alive", "proxy-authorization", "proxy-connection", "te", "trailer", "transfer-encoding", "upgrade",
  "forwarded", "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto", "x-real-ip"]);

function fail(message) {
  console.error(`synwave-web: ${message}`);
  process.exit(1);
}

const env = process.env;
const host = env.SYNWAVE_WEB_HOST || "127.0.0.1";
const portText = env.SYNWAVE_WEB_PORT || "8471";
if (!/^[0-9]{1,5}$/.test(portText) || Number(portText) > 65535) fail("SYNWAVE_WEB_PORT must be a port number");
const root = env.SYNWAVE_WEB_ROOT || "/opt/synwave/studio/dist";
const upstream = new URL(env.SYNWAVE_WEB_UPSTREAM || "http://127.0.0.1:8470");
// The server speaks plain HTTP: it is only reached on this computer.
if (upstream.protocol !== "http:" || !LOOPBACK.has(upstream.hostname)) fail("SYNWAVE_WEB_UPSTREAM must be plain HTTP on this computer");
const credentials = env.CREDENTIALS_DIRECTORY;
const certificateFile = env.SYNWAVE_WEB_TLS_CERT || (credentials ? join(credentials, "tls.crt") : "");
const keyFile = env.SYNWAVE_WEB_TLS_KEY || (credentials ? join(credentials, "tls.key") : "");
if (!certificateFile || !keyFile) fail("no certificate: there is no plain HTTP mode");
let tls;
try {
  tls = { cert: readFileSync(certificateFile), key: readFileSync(keyFile), minVersion: "TLSv1.2" };
} catch {
  fail("the certificate or its key cannot be read");
}

const forwarded = (headers) => Object.fromEntries(Object.entries(headers).filter(([name]) => !HOP.has(name)));
/** What the client sent about itself is dropped; the server is told the address this proxy sees. */
const onwardHeaders = (request) => ({ ...forwarded(request.headers), "x-forwarded-for": request.socket.remoteAddress ?? "" });
const isServerPath = (path) => path === "/ws" || path === "/api" || path.startsWith("/api/");
const target = (request, headers) => ({
  host: upstream.hostname.replace(/^\[|\]$/g, ""), port: upstream.port || 80, method: request.method, path: request.url, headers,
});

function plain(response, status, text) {
  response.writeHead(status, { ...PROTECTION, "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store" });
  response.end(`${text}\n`);
}

async function site(request, response, path) {
  if (request.method !== "GET" && request.method !== "HEAD") return plain(response, 405, "method not allowed");
  let decoded;
  try {
    decoded = decodeURIComponent(path);
  } catch {
    return plain(response, 400, "bad request");
  }
  const parts = decoded.split("/").filter(Boolean);
  // No dot files, no step out of the folder, no second kind of separator.
  if (parts.some((part) => part.startsWith(".") || part.includes("\\") || part.includes("\0"))) return plain(response, 404, "not found");
  let body;
  let file;
  try {
    // Resolved on every request: an update switches the link of the folder.
    const base = await realpath(root);
    file = await realpath(join(base, ...(parts.length ? parts : ["index.html"])));
    if (!file.startsWith(base + sep) || !(await stat(file)).isFile()) throw new Error("outside");
    body = await readFile(file);
  } catch {
    return plain(response, 404, "not found");
  }
  response.writeHead(200, {
    ...PROTECTION,
    "Content-Type": TYPES[extname(file)] || "application/octet-stream",
    "Content-Length": body.length,
    "Cache-Control": parts[0] === "assets" ? "public, max-age=31536000, immutable" : "no-cache",
  });
  response.end(request.method === "HEAD" ? undefined : body);
}

function pass(request, response) {
  const onward = httpRequest(target(request, onwardHeaders(request)), (answer) => {
    response.writeHead(answer.statusCode ?? 502, forwarded(answer.headers));
    // An event stream (the level meters) goes on piece by piece: its headers at once, nothing held back to fill a packet.
    if (String(answer.headers["content-type"] ?? "").startsWith("text/event-stream")) {
      request.socket.setNoDelay(true);
      response.flushHeaders();
    }
    // A stream the server cuts is cut for the client too, which then asks again; it must not look alive.
    answer.on("close", () => (answer.complete ? undefined : response.destroy()));
    answer.pipe(response);
  });
  onward.on("error", () => (response.headersSent ? response.destroy() : plain(response, 502, "the server does not answer")));
  response.on("close", () => onward.destroy());
  request.pipe(onward);
}

const server = createServer(tls, (request, response) => {
  const url = request.url ?? "";
  if (!url.startsWith("/")) return plain(response, 400, "bad request");
  const path = url.split("?")[0];
  if (isServerPath(path)) return pass(request, response);
  site(request, response, path).catch(() => response.destroy());
});

// The live channel: the request is repeated and both sockets are joined. Origin and Host go unchanged, the server checks them.
server.on("upgrade", (request, socket, head) => {
  socket.on("error", () => socket.destroy());
  if ((request.url ?? "").split("?")[0] !== "/ws") return socket.destroy();
  const onward = httpRequest(target(request, { ...onwardHeaders(request), connection: "Upgrade", upgrade: "websocket" }));
  onward.on("upgrade", (answer, other, first) => {
    const lines = [];
    for (let i = 0; i < answer.rawHeaders.length; i += 2) lines.push(`${answer.rawHeaders[i]}: ${answer.rawHeaders[i + 1]}`);
    socket.write(`HTTP/1.1 101 Switching Protocols\r\n${lines.join("\r\n")}\r\n\r\n`);
    if (first.length) socket.write(first);
    if (head.length) other.write(head);
    other.on("error", () => socket.destroy());
    other.on("close", () => socket.destroy());
    socket.on("close", () => other.destroy());
    other.pipe(socket).pipe(other);
  });
  onward.on("response", (answer) => {
    socket.end(`HTTP/1.1 ${answer.statusCode} Refused\r\nConnection: close\r\nContent-Length: 0\r\n\r\n`);
    answer.resume();
  });
  onward.on("error", () => socket.destroy());
  onward.end();
});

server.on("error", (error) => fail(error.message));
server.listen(Number(portText), host, () => console.log(`synwave-web: https on ${host} port ${server.address().port}`));
