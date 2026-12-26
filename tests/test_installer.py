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
import re
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import install_cm5  # noqa: E402
import manage_cm5
import synwave_control  # noqa: E402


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
                                           "SYNWAVE_SECURITY_FILE": "/run/credentials/synwave-server.service/security.json",
                                           "SYNWAVE_CERT_FILE": "/etc/synwave/tls/server.crt", "SYNWAVE_PUBLIC_PORT": "8471"})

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

    def test_the_server_is_told_the_certificate_and_port_the_apps_pair_with(self):
        self.assertEqual(self.run_installer("--apply")[0], 0)
        self.assertEqual((self.settings()["SYNWAVE_CERT_FILE"], self.settings()["SYNWAVE_PUBLIC_PORT"]),
                         ("/etc/synwave/tls/server.crt", "8471"))
        path = self.root / "etc/synwave/synwave.env"
        text = path.read_text(encoding="utf-8").replace("SYNWAVE_PUBLIC_PORT=8471", "SYNWAVE_PUBLIC_PORT=443")
        path.write_text(text, encoding="utf-8")
        self.assertEqual(self.run_installer("--apply")[0], 0)
        self.assertEqual(self.settings()["SYNWAVE_PUBLIC_PORT"], "443")
        self.assertEqual(self.run_installer("--apply", "--https-port", "9443")[0], 0)
        self.assertEqual(self.settings()["SYNWAVE_PUBLIC_PORT"], "9443")

    def test_the_stations_service_is_switched_only_when_it_is_there_and_applied(self):
        self.assertEqual(self.run_installer("--apply")[0], 0)
        code, out = self.manage("stations", "on", "--root", str(self.root))
        self.assertEqual(code, 1, out)
        unit = self.root / "etc/systemd/system/synwave-stations.service"
        unit.write_text("Description=SYNWAVE DAB+ streaming stations\n", encoding="utf-8")
        code, out = self.manage("stations", "off", "--root", str(self.root))
        self.assertEqual(code, 0, out)
        self.assertNotIn("systemctl", out)
        code, out = self.manage("stations", "on", "--root", str(self.root), "--apply")
        self.assertEqual(code, 0, out)
        self.assertIn("systemctl enable --now synwave-stations.service", out)

    def test_the_programs_that_run_as_root_find_every_module_they_import(self):
        self.assertEqual(self.run_installer("--apply")[0], 0)
        control = self.root / "opt/synwave/control"
        ours = {path.stem for path in (Path(__file__).resolve().parents[1] / "tools").glob("*.py")}
        for program in control.glob("*.py"):
            found = re.findall(r"^(?:import|from) (\w+)", program.read_text(encoding="utf-8"), flags=re.MULTILINE)
            for name in ours.intersection(found):
                self.assertTrue((control / f"{name}.py").is_file(), f"{program.name} imports {name}")

    def test_the_files_of_the_broadcast_side_are_off_until_asked_for(self):
        self.assertEqual(self.run_installer("--apply")[0], 0)
        unit = self.root / "etc/systemd/system/synwave-fm.service"
        drop_in = self.root / "etc/systemd/system/synwave-server.service.d/onair.conf"
        self.assertFalse(unit.exists() or drop_in.exists())
        code, out = self.manage("onair", "on", "--root", str(self.root))
        self.assertEqual(code, 0, out)
        self.assertIn("give --program", out)
        self.assertFalse(drop_in.exists())
        program = self.work / "synwave-fm"
        program.write_bytes(b"program")
        code, out = self.manage("onair", "on", "--root", str(self.root), "--program", str(program), "--apply")
        self.assertEqual(code, 0, out)
        self.assertIn("systemctl enable synwave-fm.service", out)
        env = (self.root / "etc/synwave/onair.env").read_text(encoding="utf-8")
        self.assertIn("SYNWAVE_EWS_FILE=/var/lib/synwave-air/warning\n", env)
        self.assertIn("SYNWAVE_BROADCAST_STATUS_FILE=/var/lib/synwave-air/fm_status.json\n", env)
        self.assertIn("EnvironmentFile=/etc/synwave/onair.env", drop_in.read_text(encoding="utf-8"))
        settings = self.root / "etc/synwave/fm.conf"
        text = settings.read_text(encoding="utf-8")
        for line in ("mpx_measure = off", "uecp = off", "ews = off"):
            self.assertIn(line + "\n", text)
        # What the operator wrote there stays.
        settings.write_text("ews = on\n", encoding="utf-8")
        self.assertEqual(self.manage("onair", "on", "--root", str(self.root), "--apply")[0], 0)
        self.assertEqual(settings.read_text(encoding="utf-8"), "ews = on\n")
        code, out = self.manage("onair", "off", "--root", str(self.root), "--apply")
        self.assertEqual(code, 0, out)
        self.assertIn("systemctl disable --now synwave-fm.service", out)
        self.assertFalse(drop_in.exists())
        self.assertEqual(self.manage("onair", "off", "--root", str(self.root))[0], 1)

    def test_the_supervisor_is_started_only_with_limits_and_never_takes_arming(self):
        self.assertEqual(self.run_installer("--apply")[0], 0)
        unit = self.root / "etc/systemd/system/synwave-supervisor.service"
        self.assertFalse(unit.exists())
        program, limits, reference = (self.work / name for name in ("sim", "limits.cfg", "reference.cfg"))
        for path in (program, limits, reference):
            path.write_bytes(path.name.encode())
        base = ("supervisor", "on", "--root", str(self.root), "--apply")
        code, out = self.manage(*base, "--limits", str(limits))
        self.assertEqual(code, 1, out)
        self.assertIn("--program", out)
        code, out = self.manage(*base, "--program", str(program))
        self.assertEqual(code, 1, out)
        self.assertIn("--limits", out)
        self.assertFalse(unit.exists())
        code, out = self.manage(*base, "--program", str(program), "--limits", str(limits))
        self.assertEqual(code, 0, out)
        text = unit.read_text(encoding="utf-8")
        self.assertNotIn("--socket-arm", text)
        self.assertNotIn("--require-first-reference", text)
        self.assertNotIn("--reference-limits", text)
        self.assertIn("User=synwave-server\n", text)
        env = (self.root / "etc/synwave/supervisor.env").read_text(encoding="utf-8")
        self.assertIn("SYNWAVE_BACKEND=supervisor\n", env)
        self.assertNotIn("ARM", env)
        code, out = self.manage(*base, "--reference-limits", str(reference), "--require-first-reference")
        self.assertEqual(code, 0, out)
        text = unit.read_text(encoding="utf-8")
        self.assertIn("--reference-limits /etc/synwave/supervisor/reference.cfg --require-first-reference'", text)
        code, out = self.manage("uninstall", "--root", str(self.root), "--apply")
        self.assertEqual(code, 0, out)
        self.assertIn("systemctl disable --now synwave-supervisor.service", out)
        self.assertFalse(unit.exists())
        self.assertFalse((self.root / "etc/systemd/system/synwave-server.service.d/supervisor.conf").exists())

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
        # Ready for signed releases; the server takes none while its own switches are off.
        self.assertIn("SYNWAVE_AGENT_ENABLED=1\n", agent)
        for switch in ("SYNWAVE_UPDATE_UPLOAD=0\n", "SYNWAVE_UPDATE_GITHUB=0\n"):
            self.assertIn(switch, (self.root / "etc/synwave/update.env").read_text(encoding="utf-8"))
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

    def wheel(self, version: str) -> Path:
        path = self.packages / f"synwave_analyzer-{version}-py3-none-any.whl"
        with zipfile.ZipFile(path, "w") as wheel:
            wheel.writestr("synwave_analyzer/__main__.py", "# analyzer " + version)
            wheel.writestr("synwave_analyzer/receiver.json", json.dumps({"frequency_hz": 98000000, "listen_port": 8095}))
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        message = self.work / "message"
        message.write_bytes(f"synwave-pkg/1|analyzer|{version}|{digest}".encode())
        signature = subprocess.run(["openssl", "pkeyutl", "-sign", "-rawin", "-inkey", str(self.key), "-in", str(message)],
                                   check=True, capture_output=True).stdout
        path.with_name(path.name + ".sha256").write_text(f"{digest}  {path.name}\n", encoding="ascii")
        path.with_name(path.name + ".sig").write_text(signature.hex() + "\n", encoding="ascii")
        return path

    def analyzer(self, state: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = manage_cm5.main(["analyzer", state, "--apply", "--root", str(self.root)])
        return code, out.getvalue()

    def test_the_analyzer_comes_in_simulation_and_stays_off_when_switched_off(self):
        self.assertEqual(self.run_installer("--apply")[0], 0)
        self.assertFalse((self.root / "etc/systemd/system/synwave-analyzer.service").exists())
        self.assertNotIn("SYNWAVE_ANALYZER_URL", self.settings())
        self.wheel("1.0.0")
        code, out = self.run_installer("--apply", "--https")
        self.assertEqual(code, 0, out)
        # A new analyzer is there but off: nobody asked for it.
        self.assertNotIn("systemctl enable synwave-analyzer.service", out)
        self.assertNotIn("SYNWAVE_ANALYZER_URL", self.settings())
        self.assertTrue((self.root / "etc/synwave/analyzer.off").is_file())
        code, out = self.run_installer("--apply", "--https", "--start-analyzer")
        self.assertEqual(code, 0, out)
        self.assertIn("systemctl enable synwave-analyzer.service", out)
        self.assertFalse((self.root / "etc/synwave/analyzer.off").exists())
        self.assertEqual(self.settings()["SYNWAVE_ANALYZER_URL"], "http://127.0.0.1:8472")
        self.assertIn("serve --synthetic\n", self.unit("synwave-analyzer.service"))
        self.assertIn("StateDirectory=synwave-analyzer\nEnvironment=HOME=%S/synwave-analyzer\n",
                      self.unit("synwave-analyzer.service"))
        settings = json.loads((self.root / "etc/synwave/analyzer.json").read_text(encoding="utf-8"))
        self.assertEqual((settings["listen_host"], settings["listen_port"]), ("127.0.0.1", 8472))
        self.assertTrue((self.root / "opt/synwave/analyzer/synwave_analyzer/__main__.py").is_file())

        code, out = self.analyzer("off")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.settings()["SYNWAVE_ANALYZER_URL"], "")
        self.wheel("1.0.1")
        code, out = self.run_installer("--apply", "--https")
        self.assertEqual(code, 0, out)
        self.assertNotIn("systemctl enable synwave-analyzer.service", out)
        self.assertEqual(self.settings()["SYNWAVE_ANALYZER_URL"], "")

        code, out = self.analyzer("on")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.settings()["SYNWAVE_ANALYZER_URL"], "http://127.0.0.1:8472")
        self.assertEqual(manage_cm5.rollback(manage_cm5.machine(str(self.root)), "analyzer", False), ["analyzer: 1.0.1 back to 1.0.0"])

    def test_another_analyzer_given_by_the_owner_is_kept_and_an_unsigned_wheel_is_refused(self):
        self.assertEqual(self.run_installer("--apply")[0], 0)
        path = self.root / "etc/synwave/synwave.env"
        path.write_text(path.read_text(encoding="utf-8") + "SYNWAVE_ANALYZER_URL=http://127.0.0.1:9000\n", encoding="utf-8")
        wheel = self.wheel("1.0.0")
        self.assertEqual(self.run_installer("--apply")[0], 0)
        self.assertEqual(self.analyzer("off")[0], 0)
        self.assertEqual(self.settings()["SYNWAVE_ANALYZER_URL"], "http://127.0.0.1:9000")
        wheel.with_name(wheel.name + ".sig").write_text("0" * 128, encoding="ascii")
        code, out = self.run_installer("--apply")
        self.assertEqual(code, 1)
        self.assertIn("signature", out)

    def test_the_update_agent_can_be_kept_off_and_an_upgrade_keeps_it_so(self):
        agent = self.root / "etc/synwave/update-agent.env"
        code, out = self.run_installer("--apply", "--https")
        self.assertEqual(code, 0, out)
        self.assertIn("systemctl enable synwave-update.service synwave-update.path synwave-control.path", out)
        code, out = self.manage("updates", "off", "--apply", "--root", str(self.root))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.run_installer("--apply", "--https")[0], 0)
        self.assertIn("SYNWAVE_AGENT_ENABLED=0\n", agent.read_text(encoding="utf-8"))
        code, out = self.manage("updates", "on", "--apply", "--root", str(self.root))
        self.assertEqual(code, 0, out)
        self.assertIn("SYNWAVE_AGENT_ENABLED=1\n", agent.read_text(encoding="utf-8"))
        self.assertFalse((self.root / "etc/synwave/updates.off").exists())

    def test_the_request_of_the_server_switches_the_analyzer(self):
        self.wheel("1.0.0")
        self.assertEqual(self.run_installer("--apply", "--https")[0], 0)
        for name in ("synwave_control.py", "manage_cm5.py", "install_cm5.py", "system_cm5.py"):
            self.assertTrue((self.root / "opt/synwave/control" / name).is_file(), name)
        request = self.root / "var/lib/synwave/control/analyzer.json"
        report = self.root / "var/lib/synwave-control/report.json"
        request.parent.mkdir(parents=True)

        def order(text: str) -> tuple[int, str]:
            request.write_text(text, encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                code = synwave_control.main(str(self.root))
            self.assertFalse(request.exists(), "an order is done once")
            return code, out.getvalue()

        code, out = order('{"on": true}')
        self.assertEqual(code, 0, out)
        self.assertIn("systemctl enable synwave-analyzer.service", out)
        self.assertEqual(self.settings()["SYNWAVE_ANALYZER_URL"], "http://127.0.0.1:8472")
        self.assertFalse((self.root / "etc/synwave/analyzer.off").exists())
        done = json.loads(report.read_text(encoding="utf-8"))
        self.assertEqual((done["on"], done["ok"]), (True, True))
        code, out = order('{"on": false}')
        self.assertEqual(code, 0, out)
        self.assertTrue((self.root / "etc/synwave/analyzer.off").is_file())
        for nonsense in ('{"on": "yes"}', "[1]", "{", '{"on": true}' + " " * 2000):
            code, out = order(nonsense)
            self.assertIn("no order to do", out)
        self.assertTrue((self.root / "etc/synwave/analyzer.off").is_file())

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

    def upgrade_to(self, version: str) -> None:
        self.package("server", version)
        self.package("studio", version)

    def target(self, name: str) -> str:
        return os.readlink(self.root / "opt/synwave" / name)

    def journal(self) -> Path:
        return self.root / install_cm5.JOURNAL

    def test_an_upgrade_that_does_not_answer_puts_everything_back(self):
        self.assertEqual(self.run_installer("--apply")[0], 0)
        unit = self.unit("synwave-server.service")
        before = self.installed()
        self.upgrade_to("1.0.1")
        for failing in ("healthy", "web_healthy"):
            with mock.patch.object(install_cm5.Installer, failing, return_value=False):
                code, out = self.run_installer("--apply", "--https", "--node", "/opt/other/bin/node")
            self.assertEqual(code, 1, failing)
            self.assertIn("the previous installation is back", out)
            self.assertEqual((self.target("server"), self.target("studio")), ("releases/server-1.0.0", "releases/studio-1.0.0"))
            self.assertEqual(self.installed(), before)
            self.assertEqual(self.unit("synwave-server.service"), unit)
            self.assertFalse(self.journal().exists())
        self.assertEqual(self.run_installer("--apply")[0], 0)
        self.assertEqual(self.target("server"), "releases/server-1.0.1")

    def test_a_rollback_leaves_alone_what_the_failed_run_did_not_change(self):
        self.assertEqual(self.run_installer("--apply")[0], 0)
        self.package("studio", "1.0.1")
        self.assertEqual(self.run_installer("--apply")[0], 0)
        self.package("server", "1.0.1")
        with mock.patch.object(install_cm5.Installer, "healthy", return_value=False):
            self.assertEqual(self.run_installer("--apply", "--start")[0], 1)
        self.assertEqual((self.target("server"), self.target("studio")), ("releases/server-1.0.0", "releases/studio-1.0.1"))

    def test_a_cut_upgrade_is_undone_by_the_next_run(self):
        self.assertEqual(self.run_installer("--apply")[0], 0)
        self.upgrade_to("1.0.1")
        real = install_cm5.Installer.point

        def cut(installer, component, folder):
            real(installer, component, folder)
            raise KeyboardInterrupt

        # The power goes: nothing is put back by the run itself.
        with mock.patch.object(install_cm5.Installer, "point", cut), \
                mock.patch.object(install_cm5.Installer, "restore_state", return_value=False):
            self.assertEqual(self.run_installer("--apply")[0], 1)
        self.assertTrue(self.journal().is_file())
        self.assertEqual(self.target("server"), "releases/server-1.0.1")
        code, out = self.run_installer("--plan")
        self.assertIn("a cut run is waiting", out)
        self.assertEqual(self.target("server"), "releases/server-1.0.1")
        with self.assertRaises(manage_cm5.Refused):
            manage_cm5.rollback(manage_cm5.machine(str(self.root)), None, True)
        for name in ("synwave-server-1.0.1.tgz", "synwave-studio-1.0.1.tgz"):
            (self.packages / name).unlink()
        code, out = self.run_installer("--apply")
        self.assertEqual(code, 0, out)
        self.assertIn("back after a cut run", out)
        self.assertEqual(self.target("server"), "releases/server-1.0.0")
        self.assertFalse(self.journal().exists())

    def node_tarball(self, version: str, extra_link: str = "") -> tuple[str, str]:
        top = f"node-v{version}-linux-arm64"
        path = self.work / f"{top}.tar.xz"
        with tarfile.open(path, "w:xz") as tar:
            for name, data in ((f"{top}/bin/node", b"node"), (f"{top}/lib/npm-cli.js", b"npm")):
                info = tarfile.TarInfo(name)
                info.size, info.mode = len(data), 0o755
                tar.addfile(info, io.BytesIO(data))
            for name, target in ((f"{top}/bin/npm", "../lib/npm-cli.js"), (f"{top}/bin/out", extra_link)):
                if target:
                    info = tarfile.TarInfo(name)
                    info.type, info.linkname = tarfile.SYMTYPE, target
                    tar.addfile(info)
        return str(path), hashlib.sha256(path.read_bytes()).hexdigest()

    def test_an_own_node_is_unpacked_apart_and_kept_on_an_upgrade(self):
        archive, digest = self.node_tarball("22.13.0")
        code, out = self.run_installer("--apply", "--node-archive", archive, "--node-sha256", digest)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.target("node"), "node-v22.13.0")
        self.assertEqual((self.root / "opt/synwave/node/bin/npm").read_bytes(), b"npm")
        self.assertIn("ExecStart=/opt/synwave/node/bin/node /opt/synwave/server/dist/server.mjs\n",
                      self.unit("synwave-server.service"))
        self.assertIn("node-v22.13.0/bin/npm ci", out)
        self.upgrade_to("1.0.1")
        self.assertEqual(self.run_installer("--apply")[0], 0)
        self.assertIn("ExecStart=/opt/synwave/node/bin/node ", self.unit("synwave-web.service"))
        newer, newer_digest = self.node_tarball("22.14.0")
        with mock.patch.object(install_cm5.Installer, "healthy", return_value=False):
            self.assertEqual(self.run_installer("--apply", "--start", "--node-archive", newer, "--node-sha256", newer_digest)[0], 1)
        self.assertEqual(self.target("node"), "node-v22.13.0")
        self.assertEqual(self.run_installer("--apply", "--node-archive", newer, "--node-sha256", newer_digest)[0], 0)
        self.assertEqual(self.target("node"), "node-v22.14.0")

    def test_a_node_archive_that_is_changed_old_or_leaves_its_folder_is_refused(self):
        archive, digest = self.node_tarball("22.13.0")
        for options, reason in ((("--node-archive", archive), "64 hexadecimal"),
                                (("--node-archive", archive, "--node-sha256", "0" * 64), "does not match"),
                                (("--node-sha256", digest), "goes with")):
            code, out = self.run_installer("--apply", *options)
            self.assertEqual(code, 1)
            self.assertIn(reason, out)
        old, old_digest = self.node_tarball("20.1.0")
        self.assertIn("22.13 or newer", self.run_installer("--apply", "--node-archive", old, "--node-sha256", old_digest)[1])
        older, older_digest = self.node_tarball("22.12.0")
        self.assertIn("22.13 or newer", self.run_installer("--apply", "--node-archive", older, "--node-sha256", older_digest)[1])
        for reported, accepted in ((b"v22.12.0\n", False), (b"v22.13.0\n", True), (b"v24.0.0\n", True)):
            with mock.patch.object(install_cm5, "run", return_value=mock.Mock(returncode=0, stdout=reported)), \
                    mock.patch.object(Path, "is_file", return_value=True):
                if accepted:
                    install_cm5.Installer.node_runs(None, "/opt/node22/bin/node")
                else:
                    with self.assertRaisesRegex(install_cm5.Refused, "22.13 or newer"):
                        install_cm5.Installer.node_runs(None, "/opt/node22/bin/node")
        self.assertEqual(list(self.root.iterdir()), [])
        bad, bad_digest = self.node_tarball("22.15.0", "../../../escape")
        code, out = self.run_installer("--apply", "--node-archive", bad, "--node-sha256", bad_digest)
        self.assertEqual(code, 1, out)
        self.assertIn("unsafe entry", out)
        self.assertFalse((self.root / "opt/synwave/node").exists())
        self.assertFalse((self.root / "etc").exists())

    def manage(self, *arguments: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = manage_cm5.main(list(arguments))
        return code, out.getvalue()

    def test_verify_checks_the_packages_and_writes_nothing(self):
        arguments = ("verify", "--packages", str(self.packages), "--public-key", self.public)
        code, out = self.manage(*arguments)
        self.assertEqual(code, 0, out)
        self.assertEqual(out.count("are right"), 2)
        (self.packages / "synwave-studio-1.0.0.tgz.sig").write_text("0" * 128, encoding="ascii")
        self.assertEqual(self.manage(*arguments)[0], 1)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_rollback_goes_to_the_previous_version_only_when_applied(self):
        self.assertEqual(self.run_installer("--apply")[0], 0)
        root = str(self.root)
        self.assertEqual(self.manage("rollback", "--root", root)[0], 1)
        self.upgrade_to("1.0.1")
        self.assertEqual(self.run_installer("--apply")[0], 0)
        code, out = self.manage("rollback", "--root", root)
        self.assertIn("server: 1.0.1 back to 1.0.0", out)
        self.assertEqual(self.target("server"), "releases/server-1.0.1")
        with mock.patch.object(install_cm5.Installer, "healthy", return_value=False):
            self.assertEqual(self.manage("rollback", "--apply", "--root", root)[0], 1)
        self.assertEqual(self.target("server"), "releases/server-1.0.1")
        code, out = self.manage("rollback", "--apply", "--root", root)
        self.assertEqual(code, 0, out)
        self.assertEqual((self.target("server"), self.target("studio")), ("releases/server-1.0.0", "releases/studio-1.0.0"))
        self.assertEqual(self.installed()["server"]["previous"]["version"], "1.0.1")

    def test_prune_removes_only_what_nothing_can_go_back_to(self):
        root = str(self.root)
        self.assertEqual(self.manage("prune", "--root", root)[0], 1)  # nothing installed
        self.assertEqual(self.run_installer("--apply")[0], 0)
        self.assertIn("no old release", self.manage("prune", "--root", root)[1])
        for version in ("1.0.1", "1.0.2"):
            self.upgrade_to(version)
            self.assertEqual(self.run_installer("--apply")[0], 0)
        releases = self.root / "opt/synwave/releases"
        for name in ("server-0.9.0", "other-0.1.0", "server-notaversion", "studio-0.9.0"):
            (releases / name).mkdir()
            (releases / name / "file").write_text("x", encoding="utf-8")
        (self.root / "opt/synwave/extra").symlink_to("releases/studio-0.9.0")
        code, out = self.manage("prune", "--root", root)
        self.assertEqual(code, 0, out)
        for name in ("server-1.0.0", "studio-1.0.0", "server-0.9.0"):
            self.assertIn(f"remove /opt/synwave/releases/{name}", out)
        self.assertTrue((releases / "server-1.0.0").is_dir(), "a plan removes nothing")
        code, out = self.manage("prune", "--apply", "--root", root)
        self.assertEqual(code, 0, out)
        left = sorted(p.name for p in releases.iterdir() if not p.name.startswith("os-"))
        self.assertEqual(left, ["other-0.1.0", "server-1.0.1", "server-1.0.2", "server-notaversion", "studio-0.9.0",
                                "studio-1.0.1", "studio-1.0.2"])
        self.assertEqual(self.manage("rollback", "--apply", "--root", root)[0], 0)
        self.assertEqual(self.target("server"), "releases/server-1.0.1")

    def test_uninstall_keeps_the_data_unless_purged_and_touches_nothing_else(self):
        root = str(self.root)
        self.assertIn("not installed", self.manage("uninstall", "--root", root)[1])
        for name in ("opt/nexuswave/keep", "etc/systemd/system/nexuswave-server.service", "var/lib/synwave/data/state.json"):
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text("x", encoding="utf-8")
        self.assertEqual(self.run_installer("--apply")[0], 0)
        code, out = self.manage("uninstall", "--root", root)
        self.assertEqual(code, 0, out)
        self.assertTrue((self.root / "opt/synwave/server").exists(), "a plan removes nothing")
        code, out = self.manage("uninstall", "--apply", "--root", root)
        self.assertEqual(code, 0, out)
        self.assertFalse((self.root / "opt/synwave").exists())
        self.assertEqual(sorted(p.name for p in (self.root / "etc/systemd/system").iterdir()), ["nexuswave-server.service"])
        for name in ("etc/synwave/security.json", "var/lib/synwave/data/state.json", "opt/nexuswave/keep"):
            self.assertTrue((self.root / name).is_file(), name)
        self.assertEqual(self.run_installer("--apply")[0], 0)
        self.assertEqual(self.manage("uninstall", "--purge", "--apply", "--root", root)[0], 0)
        self.assertFalse((self.root / "etc/synwave").exists())
        self.assertFalse((self.root / "var/lib/synwave").exists())
        self.assertTrue((self.root / "opt/nexuswave/keep").is_file())

    def test_uninstall_stops_at_a_unit_of_another_program(self):
        self.assertEqual(self.run_installer("--apply")[0], 0)
        (self.root / "etc/systemd/system/synwave-web.service").write_text("[Unit]\nDescription=another\n", encoding="utf-8")
        code, out = self.manage("uninstall", "--purge", "--apply", "--root", str(self.root))
        self.assertEqual(code, 1)
        self.assertIn("belongs to something else", out)
        self.assertTrue((self.root / "opt/synwave/server").exists())


    def tls(self, name: str) -> Path:
        return self.root / "etc/synwave/tls" / name

    def expected_fingerprint(self) -> str:
        out = subprocess.run(["openssl", "x509", "-in", str(self.tls("server.crt")), "-noout", "-fingerprint", "-sha256"],
                             check=True, capture_output=True, text=True).stdout
        return out.split("=", 1)[1].strip()

    def own_certificate(self, name: str) -> tuple[str, str]:
        key, certificate = self.work / f"{name}.key", self.work / f"{name}.crt"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
                        "-days", "2", "-subj", f"/CN={name}", "-keyout", str(key), "-out", str(certificate)],
                       check=True, capture_output=True)
        return str(certificate), str(key)

    def test_the_fingerprint_is_shown_as_the_screen_writes_it_and_does_not_change(self):
        code, out = self.run_installer("--apply")
        self.assertEqual(code, 0, out)
        first = self.expected_fingerprint()
        self.assertEqual(len(first), 95)
        shown = [first[:47], first[48:]]
        for line in shown:
            self.assertIn(line, out)
        self.upgrade_to("1.0.1")
        self.assertEqual(self.run_installer("--apply", "--https")[0], 0)
        self.assertEqual(self.expected_fingerprint(), first)
        code, out = self.manage("fingerprint", "--root", str(self.root))
        self.assertEqual(code, 0, out)
        for line in shown:
            self.assertIn(f"  {line}\n", out)
        self.assertIn("this computer only", out)
        self.assertNotIn("plan only", out)
        self.assertNotIn("PRIVATE", out)

    def test_the_fingerprint_needs_a_certificate_and_half_a_pair_is_not_replaced(self):
        self.assertEqual(self.manage("fingerprint", "--root", str(self.root))[0], 1)
        self.assertEqual(self.run_installer("--apply")[0], 0)
        certificate = self.tls("server.crt").read_bytes()
        self.tls("server.key").unlink()
        code, out = self.run_installer("--apply")
        self.assertEqual(code, 1, out)
        self.assertIn("only one of", out)
        self.assertEqual(self.tls("server.crt").read_bytes(), certificate)

    def test_a_given_certificate_must_fit_its_key_and_a_failed_upgrade_puts_the_old_one_back(self):
        self.assertEqual(self.run_installer("--apply")[0], 0)
        old = (self.tls("server.crt").read_bytes(), self.tls("server.key").read_bytes())
        mine, key = self.own_certificate("mine")
        other_key = self.own_certificate("other")[1]
        code, out = self.run_installer("--apply", "--tls-cert", mine, "--tls-key", other_key)
        self.assertEqual(code, 1, out)
        self.assertEqual((self.tls("server.crt").read_bytes(), self.tls("server.key").read_bytes()), old)
        self.upgrade_to("1.0.1")
        with mock.patch.object(install_cm5.Installer, "healthy", return_value=False):
            code, out = self.run_installer("--apply", "--https", "--https-port", "9443", "--tls-cert", mine, "--tls-key", key)
        self.assertEqual(code, 1, out)
        self.assertEqual((self.tls("server.crt").read_bytes(), self.tls("server.key").read_bytes()), old)
        self.assertEqual(self.tls("server.key").stat().st_mode & 0o777, 0o600)
        self.assertIn("SYNWAVE_WEB_PORT=8471\n", (self.root / "etc/synwave/web.env").read_text(encoding="utf-8"))
        code, out = self.run_installer("--apply", "--tls-cert", mine, "--tls-key", key)
        self.assertEqual(code, 0, out)
        self.assertIn("paired again", out)

    def linked_state(self) -> Path:
        """The state folder as systemd makes it with a dynamic user: a link to private/synwave."""
        data = self.root / "var/lib/private/synwave/data"
        (data / "history").mkdir(parents=True)
        (self.root / "var/lib/synwave").symlink_to("private/synwave")
        (data / "users.json").write_bytes(b"before")
        (data / "history/2030-01-01.jsonl").write_bytes(b"readings")
        return data

    def test_an_upgrade_copies_the_state_behind_the_link_and_a_failed_one_puts_it_back(self):
        self.assertEqual(self.run_installer("--apply")[0], 0)
        data = self.linked_state()
        self.upgrade_to("1.0.1")

        def new_server_rewrites(installer, version):
            (data / "users.json").write_bytes(b"rewritten by the new one")
            return False

        with mock.patch.object(install_cm5.Installer, "healthy", new_server_rewrites):
            self.assertEqual(self.run_installer("--apply", "--start")[0], 1)
        copy = self.root / install_cm5.STATE_COPY
        self.assertEqual((copy / "users.json").read_bytes(), b"before")
        self.assertFalse((copy / "history").exists())
        self.assertEqual((data / "users.json").read_bytes(), b"before")
        self.assertEqual(self.run_installer("--apply")[0], 0)
        (data / "users.json").write_bytes(b"later")
        self.assertIn("copy from before", self.manage("rollback", "--apply", "--root", str(self.root))[1])
        self.assertEqual((data / "users.json").read_bytes(), b"later")

    def test_a_link_inside_the_state_stops_the_upgrade_instead_of_leaving_it_out_of_the_copy(self):
        self.assertEqual(self.run_installer("--apply")[0], 0)
        data = self.linked_state()
        (data / "alarms.json").symlink_to(data / "users.json")
        self.upgrade_to("1.0.1")
        code, out = self.run_installer("--apply")
        self.assertEqual(code, 1, out)
        self.assertIn("is a link", out)
        self.assertEqual(self.target("server"), "releases/server-1.0.0")

    def installer_of_the_tree(self) -> "install_cm5.Installer":
        return install_cm5.Installer(install_cm5.parser().parse_args(["--root", str(self.root), "--packages", str(self.packages),
                                                                  "--public-host", "synwave.local", "--public-key", self.public]))

    def test_the_copy_is_never_written_through_a_link_the_server_left(self):
        copy = self.root / install_cm5.STATE_COPY
        (copy / "sub").mkdir(parents=True)
        (copy / "sub/users.json").write_bytes(b"from the copy")
        (copy / "users.json").write_bytes(b"from the copy")
        outside = self.work / "outside"
        outside.mkdir()
        (outside / "users.json").write_bytes(b"of the machine")
        data = self.root / install_cm5.STATE
        data.mkdir(parents=True)
        (data / "sub").symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(install_cm5.Refused, "behind a link"):
            self.installer_of_the_tree().restore_copy()
        self.assertEqual((outside / "users.json").read_bytes(), b"of the machine")
        shutil.rmtree(data)
        data.symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(install_cm5.Refused, "is a link"):
            self.installer_of_the_tree().restore_copy()
        self.assertEqual((outside / "users.json").read_bytes(), b"of the machine")


if __name__ == "__main__":
    unittest.main()
