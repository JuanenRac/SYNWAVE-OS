// SYNWAVE - tests/cm5_rehearsal/socket.mjs
// Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
// GPL-3.0-or-later - see LICENSE
// node socket.mjs <url> <origin> <authorization or ""> <first message or ""> <text expected in a message>
// Exit 0 when a message with the expected text arrives, 1 when the socket ends or stays silent.
const [url, origin, authorization, first, expected] = process.argv.slice(2);
const socket = new WebSocket(url, { headers: { origin, ...(authorization ? { authorization } : {}) } });
const end = (code) => process.exit(code);
setTimeout(() => end(1), 8000);
socket.onopen = () => first && socket.send(first);
socket.onmessage = (event) => String(event.data).includes(expected) && end(0);
socket.onerror = () => end(1);
socket.onclose = () => end(1);
