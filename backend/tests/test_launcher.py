"""Isolated controller tests: no real engines, model downloads or shared service ports."""
import http.client
import importlib.util
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("studio_launcher", ROOT / "scripts" / "launcher.py")
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)

SERVICE = r"""
import json, os, subprocess, sys
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer
root, name, port, model = Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]), sys.argv[4]
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
(root / (name + ".child")).write_text(str(child.pid))
print("started " + name + " model=" + model, flush=True)
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        state = json.loads((root / "work.json").read_text())
        busy = state.get(name, False)
        if self.path == "/queue":
            body = {"queue_running": [1] if busy else [], "queue_pending": []}
        elif self.path == "/slots":
            body = [{"is_processing": busy}]
        elif self.path.startswith("/api/jobs"):
            body = [{"status": "running"}] if busy else []
        else:
            body = {}
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())
    def log_message(self, *args):
        pass
HTTPServer(("127.0.0.1", port), Handler).serve_forever()
"""


class ControllerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="studio launcher ")
        self.root = Path(self.tmp.name)
        (self.root / "service.py").write_text(SERVICE)
        (self.root / "work.json").write_text("{}")
        sockets = [socket.socket() for _ in launcher.NAMES]
        for sock in sockets:
            sock.bind(("127.0.0.1", 0))
        self.ports = dict(zip(launcher.NAMES, (sock.getsockname()[1] for sock in sockets)))
        for sock in sockets:
            sock.close()
        self.port_patch = patch.dict(launcher.PORTS, self.ports)
        self.port_patch.start()
        self.manager = self.make_manager()
        self.server = None

    def make_manager(self):
        manager = launcher.Manager(self.root)

        def command(this, name):
            return ([sys.executable, "-u", str(self.root / "service.py"), str(self.root), name,
                     str(self.ports[name]), this.config["model"]], self.root, os.environ.copy())

        manager.command = types.MethodType(command, manager)
        return manager

    def tearDown(self):
        self.manager.cancel.set()
        if self.manager.thread:
            self.manager.thread.join(10)
        if self.server:
            self.server.shutdown()
            self.server.server_close()
        for record in list(self.manager.records.values()):
            launcher.stop_tree(record["identity"])
        for process in self.manager.processes.values():
            process.wait(timeout=10)
        self.port_patch.stop()
        self.tmp.cleanup()

    def wait_for(self, condition, message="condition"):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if condition():
                return
            time.sleep(0.04)
        self.fail("Timed out waiting for " + message)

    def ready(self, names):
        self.wait_for(lambda: all(
            service["state"] == "ready" for service in self.manager.status()["services"] if service["id"] in names
        ), "services to become ready")

    def perform(self, action, target):
        self.manager.action(action, target)
        self.wait_for(lambda: not self.manager.operation["active"], "action to finish")
        self.assertIsNone(self.manager.operation["error"], self.manager.operation)

    def test_group_scope_persistence_reconnect_and_process_tree_cleanup(self):
        self.manager.save_config({**self.manager.config, "mode": "render", "render_host": "0.0.0.0"})
        self.perform("start", "selected")
        self.ready(("llama", "comfy"))
        self.assertEqual(set(self.manager.records), {"llama", "comfy"})
        children = [int((self.root / (name + ".child")).read_text()) for name in ("llama", "comfy")]
        self.assertTrue(all(launcher.identity(pid) for pid in children))
        reconnected = self.make_manager()
        self.assertEqual(reconnected.config["mode"], "render")
        self.assertEqual(reconnected.config["render_host"], "0.0.0.0")
        self.assertTrue(all(reconnected._owned(name) for name in ("llama", "comfy")))
        self.assertIn("started llama", reconnected.tail("llama")["out"])
        reconnected.save_config({**reconnected.config, "mode": "web"})
        reconnected.action("stop", "selected")
        self.wait_for(lambda: not reconnected.operation["active"])
        self.assertTrue(all(self.manager._owned(name) for name in ("llama", "comfy")))
        reconnected.action("stop", "comfy")
        self.wait_for(lambda: not reconnected.operation["active"])
        self.assertIsNone(reconnected.operation["error"])
        self.assertFalse(launcher.identity(children[1]))
        self.assertTrue(self.manager._owned("llama"))
        self.perform("stop", "llama")
        self.assertFalse(launcher.identity(children[0]))

    def test_busy_render_and_prompt_prefetch_delay_stop_and_can_cancel(self):
        self.perform("start", "comfy")
        self.perform("start", "llama")
        self.ready(("llama", "comfy"))
        for name in ("comfy", "llama"):
            with self.subTest(busy=name):
                (self.root / "work.json").write_text(json.dumps({name: True}))
                self.manager.action("stop", "comfy")
                self.wait_for(lambda: "Waiting for" in self.manager.operation["message"])
                self.assertTrue(self.manager._owned("comfy"))
                with self.assertRaises(launcher.UserError):
                    self.manager.save_config(dict(self.manager.config))
                self.manager.cancel.set()
                self.wait_for(lambda: not self.manager.operation["active"])
                self.assertTrue(self.manager._owned("comfy"))
        (self.root / "work.json").write_text("{}")
        self.perform("stop", "comfy")
        self.assertFalse(self.manager._owned("comfy"))

    def test_restart_waits_for_api_queue_then_applies_saved_configuration(self):
        self.perform("start", "backend")
        self.ready(("backend",))
        before = self.manager.records["backend"]["identity"]
        (self.root / "work.json").write_text('{"backend": true}')
        self.manager.save_config({**self.manager.config, "mode": "web", "model": "other.gguf"})
        status = next(s for s in self.manager.status()["services"] if s["id"] == "backend")
        self.assertTrue(status["changed"])
        self.manager.action("restart", "backend")
        self.wait_for(lambda: "Waiting for" in self.manager.operation["message"])
        self.assertTrue(launcher.owned(before))
        (self.root / "work.json").write_text("{}")
        self.wait_for(lambda: not self.manager.operation["active"])
        self.assertIsNone(self.manager.operation["error"])
        self.ready(("backend",))
        self.assertNotEqual(before, self.manager.records["backend"]["identity"])
        self.assertIn("model=other.gguf", self.manager.tail("backend")["out"])
        self.assertFalse(next(s for s in self.manager.status()["services"] if s["id"] == "backend")["changed"])

    def test_external_port_and_stale_identity_never_get_stopped(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", self.ports["frontend"]))
            sock.listen()
            self.assertEqual(next(s for s in self.manager.status()["services"] if s["id"] == "frontend")["state"], "external")
            self.manager.action("start", "frontend")
            self.wait_for(lambda: not self.manager.operation["active"])
            self.assertIn("outside this manager", self.manager.operation["error"])
            self.perform("stop", "frontend")
            self.assertTrue(launcher.listening("127.0.0.1", self.ports["frontend"]))
        self.perform("start", "frontend")
        self.ready(("frontend",))
        actual = dict(self.manager.records["frontend"]["identity"])
        self.manager.records["frontend"]["identity"]["start"] = "stale"
        self.assertFalse(self.manager._owned("frontend"))
        self.perform("stop", "frontend")
        self.assertTrue(launcher.owned(actual))
        self.manager.records["frontend"]["identity"] = actual

    def test_unresponsive_managed_service_is_not_assumed_idle(self):
        self.perform("start", "llama")
        self.ready(("llama",))
        with patch.object(launcher, "get_json", side_effect=launcher.UserError("not ready")):
            reason = self.manager.busy_reason(("llama",))
        self.assertIn("cannot confirm", reason)
        self.assertIn("idle", reason)

    def test_http_token_origin_host_validation_config_and_log_routes(self):
        self.server = launcher.ControlServer(self.manager)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()

        def request(path, body=None, headers=None, raw=None):
            connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
            default = {"X-Launcher-Token": self.server.token, "Content-Type": "application/json"}
            default.update(headers or {})
            method = "POST" if body is not None or raw is not None else "GET"
            connection.request(method, path, body=raw if raw is not None else json.dumps(body) if body is not None else None,
                               headers=default)
            response = connection.getresponse()
            result = response.read()
            connection.close()
            return response.status, result

        self.assertEqual(request("/")[0], 200)
        self.assertEqual(request("/api/status")[0], 200)
        for headers in ({"X-Launcher-Token": ""}, {"Origin": "https://evil.example"}, {"Host": "evil.example"}):
            self.assertEqual(request("/api/status", headers=headers)[0], 403)
            self.assertEqual(request("/api/action", {"action": "stop", "target": "selected"}, headers=headers)[0], 403)
        updated = {**self.manager.config, "mode": "web"}
        self.assertEqual(request("/api/config", updated)[0], 200)
        self.assertEqual(self.make_manager().config, updated)
        for body in ({**updated, "render_host": "bad-host"}, {**updated, "model": "../escape.gguf"}, [], {}):
            self.assertEqual(request("/api/config", body)[0], 400)
        self.assertEqual(request("/api/action", {"action": "execute", "target": "frontend"})[0], 400)
        self.assertEqual(request("/api/config", raw="broken-json")[0], 400)
        self.assertEqual(request("/api/config", raw=" " * 9000)[0], 400)
        self.assertEqual(request("/api/logs/unknown")[0], 400)
        self.assertEqual(request("/api/logs/llama")[0], 200)
        self.assertEqual(request("/api/not-found")[0], 404)

    def test_command_lines_preserve_engine_settings_and_web_only_environment(self):
        models = self.root / "backend" / "models"
        models.mkdir(parents=True)
        (models / launcher.DEFAULT_MODEL).touch()
        manager = launcher.Manager(self.root)
        manager.config.update(mode="web", render_host="0.0.0.0", ui_host="0.0.0.0")
        with patch("pathlib.Path.is_file", return_value=True), patch("pathlib.Path.is_dir", return_value=True):
            command, cwd, env = manager.command("llama")
            self.assertEqual(command[command.index("--host") + 1], "0.0.0.0")
            self.assertIn("--slots", command)
            self.assertEqual(command[command.index("-c") + 1], "3072")
            self.assertEqual(command[command.index("-n") + 1], "2800")
            command, cwd, env = manager.command("comfy")
            self.assertEqual(command[command.index("--listen") + 1], "0.0.0.0")
            self.assertIn("utf8", command)
            command, cwd, env = manager.command("backend")
            self.assertEqual(env["IMAGINE_WEB_ONLY"], "true")
            manager.config["mode"] = "all"
            self.assertEqual(manager.command("backend")[2]["IMAGINE_WEB_ONLY"], "false")

    def test_reopening_uses_one_controller_and_applies_shortcut_selection(self):
        scripts = self.root / "scripts"
        scripts.mkdir()
        import shutil
        shutil.copyfile(ROOT / "scripts" / "launcher.py", scripts / "launcher.py")
        command = [sys.executable, str(scripts / "launcher.py"), "--no-browser"]
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            info_path = self.root / "engines" / "launcher" / "control.json"
            self.wait_for(info_path.exists, "isolated control panel to start")
            before = json.loads(info_path.read_text())
            repeated = subprocess.run(
                command + ["--mode", "render", "--render-host", "0.0.0.0", "--action", "restart"],
                capture_output=True, text=True, timeout=10,
            )
            self.assertEqual(repeated.returncode, 0, repeated.stdout + repeated.stderr)
            self.assertIn("?intent=restart#", repeated.stdout)
            self.assertEqual(json.loads(info_path.read_text()), before)
            self.assertEqual(self.make_manager().config["mode"], "render")
            self.assertEqual(self.make_manager().config["render_host"], "0.0.0.0")
            self.assertIsNone(process.poll())
        finally:
            process.terminate()
            process.communicate(timeout=10)

    @unittest.skipIf(os.name == "nt", "nvm lookup is used by Linux desktop launches")
    def test_desktop_finds_nvm_major_version_and_clears_inherited_network_access(self):
        manager = launcher.Manager(self.root)
        (self.root / ".nvmrc").write_text("26\n")
        nvm = self.root / "nvm"
        for version in ("v26.9.0", "v26.12.0", "v25.99.0"):
            node = nvm / "versions" / "node" / version / "bin" / "node"
            node.parent.mkdir(parents=True)
            node.touch()
        vite = self.root / "frontend" / "node_modules" / "vite" / "bin" / "vite.js"
        vite.parent.mkdir(parents=True)
        vite.touch()
        with patch.dict(os.environ, {"NVM_DIR": str(nvm), "IMAGINE_LISTEN_ALL": "1"}), \
                patch.object(launcher.subprocess, "run", return_value=types.SimpleNamespace(returncode=0, stdout="26.12.0\n")):
            command, _, env = manager.command("frontend")
            self.assertEqual(command[0], str(nvm / "versions" / "node" / "v26.12.0" / "bin" / "node"))
            self.assertNotIn("IMAGINE_LISTEN_ALL", env)
            manager.config["ui_host"] = "0.0.0.0"
            self.assertEqual(manager.command("frontend")[2]["IMAGINE_LISTEN_ALL"], "1")


if __name__ == "__main__":
    unittest.main()
