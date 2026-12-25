# =============================================================================
# SYNWAVE - tests/test_web_proxy.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""The HTTPS front of Studio, run for real against a stand-in server, and its unit and settings."""
import http.client
import os
import re
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROXY = ROOT / "tools" / "synwave_web.mjs"


class Upstream(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    release = threading.Event()

    def answer(self):
        if self.path == "/api/levels/stream":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(b"event: hello\n\n")
            self.wfile.flush()
            # The second event only once the client has the first: a proxy that holds the stream back never gets there.
            if self.release.wait(20):
                self.wfile.write(b"event: levels\n\n")
            self.close_connection = True
            return
        if self.headers.get("Upgrade") == "websocket":
            self.send_response(101)
            self.send_header("Upgrade", "websocket")
            self.send_header("Connection", "Upgrade")
            # Echoed for the test to read; without line breaks, it cannot add headers of its own.
            self.send_header("X-Origin", self.headers.get("Origin", "").replace("\r", "").replace("\n", ""))
            self.end_headers()
            self.wfile.write(self.rfile.read(4))
            self.close_connection = True
            return
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        text = f"{self.command} {self.path} {self.headers.get('Authorization')} {self.headers.get('X-Forwarded-For')} ".encode() + body
        self.send_response(200)
        self.send_header("Content-Length", str(len(text)))
        self.end_headers()
        self.wfile.write(text)

    do_GET = do_POST = answer


class SettingsTest(unittest.TestCase):
    def test_https_listens_on_this_computer_and_reaches_the_server_there(self):
        lines = (ROOT / "config" / "web.env").read_text(encoding="utf-8").splitlines()
        values = dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))
        self.assertEqual(values["SYNWAVE_WEB_HOST"], "127.0.0.1")
        self.assertEqual(values["SYNWAVE_WEB_PORT"], "8471")
        self.assertEqual(values["SYNWAVE_WEB_UPSTREAM"], "http://127.0.0.1:8470")

    def test_the_unit_has_no_root_and_keeps_the_key_with_root(self):
        unit = (ROOT / "systemd" / "synwave-web.service").read_text(encoding="utf-8")
        for setting in ("DynamicUser=yes", "NoNewPrivileges=yes", "ProtectSystem=strict", "LoadCredential=tls.key:/etc/synwave/tls/server.key"):
            self.assertIn(setting, unit)


@unittest.skipUnless(shutil.which("node") and shutil.which("openssl"), "needs node and openssl")
class ProxyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        work = Path(folder.name)
        site = work / "site"
        (site / "assets").mkdir(parents=True)
        (site / "index.html").write_text("<p>studio</p>", encoding="utf-8")
        (site / "assets" / "a.js").write_text("1", encoding="utf-8")
        (site / ".hidden").write_text("no", encoding="utf-8")
        (work / "secret").write_text("no", encoding="utf-8")
        cls.certificate, key = work / "tls.crt", work / "tls.key"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-days", "2",
                        "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost", "-keyout", str(key), "-out", str(cls.certificate)],
                       check=True, capture_output=True)
        upstream = ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
        threading.Thread(target=upstream.serve_forever, daemon=True).start()
        cls.addClassCleanup(upstream.server_close)
        cls.addClassCleanup(upstream.shutdown)
        env = {**os.environ, "SYNWAVE_WEB_PORT": "0", "SYNWAVE_WEB_ROOT": str(site), "SYNWAVE_WEB_TLS_CERT": str(cls.certificate),
               "SYNWAVE_WEB_TLS_KEY": str(key), "SYNWAVE_WEB_UPSTREAM": f"http://127.0.0.1:{upstream.server_address[1]}"}
        process = subprocess.Popen(["node", str(PROXY)], env=env, stdout=subprocess.PIPE, text=True)
        cls.addClassCleanup(process.wait)
        cls.addClassCleanup(process.stdout.close)
        cls.addClassCleanup(process.terminate)
        match = re.search(r"port (\d+)", process.stdout.readline())
        assert match, "the proxy did not start"
        cls.port = int(match.group(1))

    def context(self):
        context = ssl.create_default_context(cafile=str(self.certificate))
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        return context

    def ask(self, path, method="GET", body=None, headers=None):
        connection = http.client.HTTPSConnection("localhost", self.port, context=self.context(), timeout=10)
        try:
            connection.request(method, path, body=body, headers=headers or {})
            answer = connection.getresponse()
            return answer.status, dict(answer.getheaders()), answer.read()
        finally:
            connection.close()

    def test_the_site_is_served_with_its_protections(self):
        status, headers, body = self.ask("/")
        self.assertEqual((status, body), (200, b"<p>studio</p>"))
        self.assertIn("default-src 'self'", headers["Content-Security-Policy"])
        self.assertEqual(headers["Cache-Control"], "no-cache")
        self.assertIn("immutable", self.ask("/assets/a.js")[1]["Cache-Control"])

    def test_nothing_outside_the_site_is_served(self):
        for path in ("/../secret", "/%2e%2e/secret", "/..%2fsecret", "/%5c..%5csecret", "/.hidden", "/assets", "/%zz", "/none"):
            with self.subTest(path=path):
                status, _, body = self.ask(path)
                self.assertIn(status, (400, 404))
                self.assertNotEqual(body, b"no")
        self.assertEqual(self.ask("/", "POST", b"x")[0], 405)

    def test_the_api_is_passed_on_without_forged_addresses(self):
        status, _, body = self.ask("/api/v1/me?a=1", "POST", b"data",
                                   {"Authorization": "Bearer t", "X-Forwarded-For": "10.0.0.1"})
        self.assertEqual((status, body), (200, b"POST /api/v1/me?a=1 Bearer t 127.0.0.1 data"))

    def test_an_event_stream_is_passed_on_as_it_comes(self):
        Upstream.release.clear()
        self.addCleanup(Upstream.release.set)
        connection = http.client.HTTPSConnection("localhost", self.port, context=self.context(), timeout=10)
        self.addCleanup(connection.close)
        connection.request("GET", "/api/levels/stream")
        answer = connection.getresponse()
        self.assertEqual(answer.getheader("Content-Type"), "text/event-stream")
        self.assertEqual(answer.readline(), b"event: hello\n")
        Upstream.release.set()
        self.assertEqual(answer.read(), b"\nevent: levels\n\n")

    def test_the_live_channel_is_joined_and_keeps_its_origin(self):
        with socket.create_connection(("127.0.0.1", self.port), timeout=10) as raw:
            with self.context().wrap_socket(raw, server_hostname="localhost") as link:
                self.assertIn(link.version(), ("TLSv1.2", "TLSv1.3"))
                link.sendall(b"GET /ws HTTP/1.1\r\nHost: localhost\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n"
                             b"Origin: https://localhost:8471\r\n\r\n")
                got = b""
                while b"\r\n\r\n" not in got:
                    got += link.recv(4096)
                self.assertIn(b"101", got.split(b"\r\n", 1)[0])
                self.assertIn(b"X-Origin: https://localhost:8471", got)
                link.sendall(b"ping")
                rest = got.split(b"\r\n\r\n", 1)[1]
                while len(rest) < 4:
                    chunk = link.recv(4096)
                    self.assertTrue(chunk)
                    rest += chunk
                self.assertEqual(rest, b"ping")

    def test_it_refuses_a_server_elsewhere_and_to_run_without_a_certificate(self):
        for env in ({"SYNWAVE_WEB_UPSTREAM": "http://192.0.2.1:8470"}, {"SYNWAVE_WEB_TLS_CERT": "", "CREDENTIALS_DIRECTORY": ""}):
            done = subprocess.run(["node", str(PROXY)], env={**os.environ, **env}, capture_output=True, timeout=30)
            self.assertEqual(done.returncode, 1)


if __name__ == "__main__":
    unittest.main()
