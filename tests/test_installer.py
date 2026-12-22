# =============================================================================
# SYNWAVE - tests/test_installer.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""The installer, run into a staging tree with packages signed by a key made for the test."""
import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import install_cm5  # noqa: E402


@unittest.skipUnless(os.name == "posix" and shutil.which("openssl"), "the installer is for Linux and needs openssl")
class InstallerTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name)
        self.root = self.work / "root"
        self.packages = self.work / "packages"
        self.packages.mkdir()
        self.root.mkdir()
        self.key = self.work / "test-key.pem"
        subprocess.run(["openssl", "genpkey", "-algorithm", "ed25519", "-out", str(self.key)], check=True, capture_output=True)
        der = subprocess.run(["openssl", "pkey", "-in", str(self.key), "-pubout", "-outform", "DER"], check=True, capture_output=True).stdout
        self.public = der[-32:].hex()
        self.package("server", "1.0.0")
        self.package("studio", "1.0.0")

    def package(self, component: str, version: str, extra: dict[str, bytes] | None = None):
        files = {"dist/index.html": b"<!doctype html>"} if component == "studio" else {
            "dist/server.mjs": b"// server", "dist/update-agent.mjs": b"// agent",
            "package.json": json.dumps({"version": version}).encode(), "package-lock.json": b"{}"}
        files.update(extra or {})
        path = self.packages / f"synwave-{component}-{version}.tgz"
        with tarfile.open(path, "w:gz") as tar:
            for name, data in files.items():
                info = tarfile.TarInfo(name)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        message = self.work / "message"
        message.write_bytes(f"synwave-pkg/1|{component}|{version}|{digest}".encode())
        signature = subprocess.run(["openssl", "pkeyutl", "-sign", "-rawin", "-inkey", str(self.key), "-in", str(message)],
                                   check=True, capture_output=True).stdout
        path.with_name(path.name + ".sha256").write_text(f"{digest}  {path.name}\n", encoding="ascii")
        path.with_name(path.name + ".sig").write_text(signature.hex() + "\n", encoding="ascii")
        return path

    def run_installer(self, *extra: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = install_cm5.main(["--root", str(self.root), "--packages", str(self.packages), "--public-host", "synwave.local",
                                     "--public-key", self.public, *extra])
        return code, out.getvalue()

    def installed(self) -> dict:
        return json.loads((self.root / "var/lib/synwave-update/installed.json").read_text(encoding="utf-8"))

    def test_the_plan_is_the_default_and_changes_nothing(self):
        for extra in ((), ("--plan",)):
            code, out = self.run_installer(*extra)
            self.assertEqual(code, 0, out)
            self.assertIn("nothing was changed", out)
            self.assertEqual(list(self.root.iterdir()), [])

    def settings(self) -> dict[str, str]:
        lines = (self.root / "etc/synwave/synwave.env").read_text(encoding="utf-8").splitlines()
        return dict(line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))

    def test_the_server_gets_its_data_folder_and_a_first_administrator_that_is_never_printed(self):
        code, out = self.run_installer("--apply")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.settings()["SYNWAVE_DATA_DIR"], "/var/lib/synwave/data")
        self.assertEqual(self.settings()["SYNWAVE_SECURITY_FILE"], "/run/credentials/synwave-server.service/security.json")
        self.assertEqual(self.settings()["SYNWAVE_TRUST_PROXY"], "0")
        drop_in = (self.root / "etc/systemd/system/synwave-server.service.d/security.conf").read_text(encoding="utf-8")
        self.assertIn("LoadCredential=security.json:/etc/synwave/security.json", drop_in)
        token_file = self.root / "etc/synwave/first-admin-token"
        security_file = self.root / "etc/synwave/security.json"
        for path in (token_file, security_file):
            self.assertEqual(path.stat().st_mode & 0o777, 0o600, path.name)
        token = token_file.read_text(encoding="ascii").strip()
        self.assertGreaterEqual(len(token), 40)
        self.assertNotIn(token, out)
        entry = json.loads(security_file.read_text(encoding="utf-8"))["tokens"]
        self.assertEqual(entry, [{"actor": "admin", "role": "administrator", "token_sha256": hashlib.sha256(token.encode()).hexdigest()}])
        before = security_file.read_bytes()
        token_file.unlink()
        self.assertEqual(self.run_installer("--apply")[0], 0)
        self.assertEqual(security_file.read_bytes(), before)
        self.assertFalse(token_file.exists(), "a token the owner removed is not made again")

    def test_the_proxy_is_trusted_only_with_https_and_own_values_are_kept(self):
        self.assertEqual(self.run_installer("--apply")[0], 0)
        path = self.root / "etc/synwave/synwave.env"
        path.write_text("SYNWAVE_DATA_DIR=/var/lib/synwave/mine\nSYNWAVE_SECURITY_FILE=\nSYNWAVE_TRUST_PROXY=0", encoding="utf-8")
        self.assertEqual(self.run_installer("--apply")[0], 0)
        self.assertEqual(self.settings()["SYNWAVE_TRUST_PROXY"], "0")
        self.assertEqual(self.run_installer("--apply", "--https")[0], 0)
        self.assertEqual(self.settings(), {"SYNWAVE_DATA_DIR": "/var/lib/synwave/mine", "SYNWAVE_TRUST_PROXY": "1",
                                           "SYNWAVE_SECURITY_FILE": "/run/credentials/synwave-server.service/security.json"})

    def unit(self, name: str) -> str:
        return (self.root / "etc/systemd/system" / name).read_text(encoding="utf-8")

    def test_another_node_goes_into_the_installed_units_and_is_kept_on_an_upgrade(self):
        code, out = self.run_installer("--apply", "--node", "/opt/node22/bin/node")
        self.assertEqual(code, 0, out)
        self.assertIn("/opt/node22/bin/npm ci", out)
        for name, script in (("synwave-server.service", "server/dist/server.mjs"), ("synwave-web.service", "web/synwave_web.mjs"),
                             ("synwave-update.service", "update-agent/update-agent.mjs")):
            self.assertIn(f"ExecStart=/opt/node22/bin/node /opt/synwave/{script}\n", self.unit(name))
        self.assertIn("Environment=PATH=/opt/node22/bin:/usr/sbin:", self.unit("synwave-update.service"))
        before = self.unit("synwave-update.service")
        self.assertEqual(self.run_installer("--apply")[0], 0)
        self.assertEqual(self.unit("synwave-update.service"), before)

    def test_the_default_node_leaves_the_units_as_shipped_and_unsafe_paths_are_refused(self):
        self.assertEqual(self.run_installer("--apply")[0], 0)
        self.assertEqual(self.unit("synwave-update.service"), (ROOT / "systemd/synwave-update.service").read_text(encoding="utf-8"))
        for node in ("node", "/home/x/node", "/tmp/node", "/opt/../tmp/node", "/opt/node 22/node", "/root/node"):
            code, out = self.run_installer("--apply", "--node", node)
            self.assertEqual(code, 1, node)
            self.assertIn("--node must be", out)

    def test_apply_installs_and_leaves_everything_off(self):
        code, out = self.run_installer("--apply")
        self.assertEqual(code, 0, out)
        self.assertNotIn("systemctl enable", out)
        self.assertEqual((self.root / "opt/synwave/server/dist/server.mjs").read_bytes(), b"// server")
        self.assertTrue((self.root / "opt/synwave/studio/dist/index.html").is_file())
        self.assertTrue((self.root / "opt/synwave/web/synwave_web.mjs").is_file())
        self.assertTrue((self.root / "etc/synwave/tls/server.key").is_file())
        settings = (self.root / "etc/synwave/synwave.env").read_text(encoding="utf-8")
        self.assertIn("SYNWAVE_HOST=127.0.0.1\n", settings)
        self.assertIn("SYNWAVE_ALLOWED_ORIGINS=https://synwave.local:8471\n", settings)
        self.assertIn("SYNWAVE_WEB_HOST=127.0.0.1\n", (self.root / "etc/synwave/web.env").read_text(encoding="utf-8"))
        agent = (self.root / "etc/synwave/update-agent.env").read_text(encoding="utf-8")
        self.assertIn("SYNWAVE_AGENT_ENABLED=0\n", agent)
        self.assertIn(f"SYNWAVE_UPDATE_PUBLIC_KEY={self.public}\n", agent)
        self.assertEqual(self.installed()["studio"], {"version": "1.0.0", "folder": "studio-1.0.0"})

    def test_an_upgrade_keeps_settings_and_certificate_and_remembers_the_previous_version(self):
        self.assertEqual(self.run_installer("--apply")[0], 0)
        settings = self.root / "etc/synwave/synwave.env"
        settings.write_text("SYNWAVE_HOST=127.0.0.1\nMINE=1\n", encoding="utf-8")
        key = (self.root / "etc/synwave/tls/server.key").read_bytes()
        self.package("server", "1.0.1")
        code, out = self.run_installer("--apply", "--https")
        self.assertEqual(code, 0, out)
        self.assertIn("systemctl enable synwave-web.service", out)
        self.assertIn("MINE=1", settings.read_text(encoding="utf-8"))
        self.assertEqual((self.root / "etc/synwave/tls/server.key").read_bytes(), key)
        self.assertEqual(self.installed()["server"]["previous"], {"version": "1.0.0", "folder": "server-1.0.0"})
        self.assertNotIn("previous", self.installed()["studio"])

    def test_an_address_typed_on_a_later_run_reaches_the_installed_settings_and_is_then_kept(self):
        web = self.root / "etc/synwave/web.env"
        self.assertEqual(self.run_installer("--apply")[0], 0)
        code, out = self.run_installer("--https", "--https-bind", "192.0.2.7", "--https-port", "9443")
        self.assertEqual(code, 0, out)
        self.assertIn("write the given HTTPS address and port", out)
        self.assertIn("SYNWAVE_WEB_HOST=127.0.0.1\n", web.read_text(encoding="utf-8"))
        self.assertEqual(self.run_installer("--apply", "--https", "--https-bind", "192.0.2.7", "--https-port", "9443")[0], 0)
        self.assertIn("SYNWAVE_WEB_HOST=192.0.2.7\n", web.read_text(encoding="utf-8"))
        self.assertIn("SYNWAVE_WEB_PORT=9443\n", web.read_text(encoding="utf-8"))
        self.assertEqual(self.settings()["SYNWAVE_ALLOWED_ORIGINS"],
                         "https://synwave.local:8471,https://synwave.local:9443")
        before = web.read_bytes()
        code, out = self.run_installer("--apply", "--https")
        self.assertEqual(code, 0, out)
        self.assertEqual(web.read_bytes(), before)
        self.assertIn("https://synwave.local:9443 (listening on 192.0.2.7)", out)

    def test_an_older_version_is_refused(self):
        self.package("server", "1.0.1")
        self.assertEqual(self.run_installer("--apply")[0], 0)
        (self.packages / "synwave-server-1.0.1.tgz").unlink()
        code, out = self.run_installer("--apply")
        self.assertEqual(code, 1)
        self.assertIn("older", out)

    def test_a_package_that_is_not_signed_or_was_changed_is_refused(self):
        path = self.packages / "synwave-server-1.0.0.tgz"
        signature = path.with_name(path.name + ".sig")
        good = signature.read_text(encoding="ascii")
        signature.write_text("0" * 128, encoding="ascii")
        self.assertIn("signature", self.run_installer("--apply")[1])
        signature.unlink()
        self.assertIn("sign the package first", self.run_installer("--apply")[1])
        signature.write_text(good, encoding="ascii")
        path.write_bytes(path.read_bytes() + b"x")
        self.assertIn(".sha256", self.run_installer("--apply")[1])
        self.assertEqual(list(self.root.iterdir()), [])

    def test_a_signed_package_that_leaves_its_folder_is_refused(self):
        self.package("studio", "1.0.0", {"../escape": b"x"})
        code, out = self.run_installer("--apply")
        self.assertEqual(code, 1)
        self.assertIn("unsafe entry", out)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_ports_of_other_software_are_refused(self):
        for port in ("80", "443", "3000", "8443", "8470", "18081", "18090", "18190", "18444", "18543"):
            code, out = self.run_installer("--https-port", port)
            self.assertEqual(code, 1, port)
            self.assertIn("belongs to other software", out)

    def test_folders_and_units_of_others_are_not_touched(self):
        foreign = self.root / "opt/synwave/other"
        foreign.parent.mkdir(parents=True)
        foreign.write_text("x", encoding="utf-8")
        self.assertIn("did not put there", self.run_installer("--apply")[1])
        foreign.unlink()
        unit = self.root / "etc/systemd/system/synwave-web.service"
        unit.parent.mkdir(parents=True)
        unit.write_text("[Unit]\nDescription=another\n", encoding="utf-8")
        self.assertIn("belongs to something else", self.run_installer("--apply")[1])


if __name__ == "__main__":
    unittest.main()
