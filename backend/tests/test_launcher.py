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
from unittest import mock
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
        if self.path == "/api/queue":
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
        self.assertEqual(set(self.manager.records), {"llama", "comfy", "info"})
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
        for name in ("comfy", "llama", "backend"):
            self.perform("start", name)
        self.ready(("llama", "comfy", "backend"))
        for name in ("comfy", "llama", "backend"):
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
            self.manager.action("stop", "frontend")
            self.wait_for(lambda: not self.manager.operation["active"])
            self.assertIn("outside this manager", self.manager.operation["error"])
            self.assertTrue(launcher.listening("127.0.0.1", self.ports["frontend"]))
        self.perform("start", "frontend")
        self.ready(("frontend",))
        actual = dict(self.manager.records["frontend"]["identity"])
        try:
            self.manager.records["frontend"]["identity"]["start"] = "stale"
            self.assertFalse(self.manager._owned("frontend"))
            self.manager.action("stop", "frontend")
            self.wait_for(lambda: not self.manager.operation["active"])
            self.assertIn("outside this manager", self.manager.operation["error"])
            self.assertTrue(launcher.owned(actual))
        finally:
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
        for body in (
            {**updated, "render_host": "bad-host"}, {**updated, "model": "../escape.gguf"},
            {**updated, "llm_gpu_layers": -1}, {**updated, "llm_gpu_layers": 1000},
            {**updated, "llm_kv_offload": "yes"}, [], {},
        ):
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
            self.assertEqual(command[command.index("-ngl") + 1], "999")
            self.assertEqual(command[command.index("--reasoning") + 1], "off")
            self.assertNotIn("--reasoning-effort", command)
            self.assertNotIn("--no-kv-offload", command)
            self.assertNotIn("--sleep-idle-seconds", command)
            manager.config["model"] = "Muse-Glimmer-1.5-30B-Uncensored-IQ2_M.gguf"
            command, cwd, env = manager.command("llama")
            self.assertEqual(command[command.index("--reasoning") + 1], "on")
            self.assertEqual(command[command.index("--reasoning-effort") + 1], "low")
            manager.config["model"] = launcher.DEFAULT_MODEL
            manager.config.update(llm_gpu_layers=0, llm_kv_offload=False, low_vram_mode=True)
            command, cwd, env = manager.command("llama")
            self.assertEqual(command[command.index("-ngl") + 1], "0")
            self.assertIn("--no-kv-offload", command)
            self.assertEqual(command[command.index("--sleep-idle-seconds") + 1], "1")
            command, cwd, env = manager.command("comfy")
            self.assertEqual(command[command.index("--listen") + 1], "0.0.0.0")
            self.assertIn("utf8", command)
            command, cwd, env = manager.command("backend")
            self.assertEqual(env["IMAGINE_WEB_ONLY"], "true")
            self.assertEqual(env["IMAGINE_LOW_VRAM"], "true")
            manager.config["mode"] = "all"
            manager.config["low_vram_mode"] = False
            self.assertEqual(manager.command("backend")[2]["IMAGINE_WEB_ONLY"], "false")
            self.assertEqual(manager.command("backend")[2]["IMAGINE_LOW_VRAM"], "false")
            command, cwd, env = manager.command("info")
            self.assertEqual(cwd, self.root / "backend")
            self.assertEqual(command[command.index("--host") + 1], "0.0.0.0")
            self.assertIn("app.render_info:app", command)
            self.assertEqual(env["IMAGINE_LOW_VRAM"], "false")
            manager.config["low_vram_mode"] = True
            self.assertEqual(manager.command("info")[2]["IMAGINE_LOW_VRAM"], "true")

    def test_old_launcher_settings_gain_vram_defaults(self):
        state = self.root / "engines" / "launcher"
        state.mkdir(parents=True)
        (state / "settings.json").write_text(json.dumps({
            "mode": "render", "render_host": "127.0.0.1",
            "ui_host": "127.0.0.1", "model": launcher.DEFAULT_MODEL,
        }))
        restored = launcher.Manager(self.root)
        self.assertEqual(restored.config["llm_gpu_layers"], 999)
        self.assertTrue(restored.config["llm_kv_offload"])
        self.assertFalse(restored.config["low_vram_mode"])

    def test_llama_uses_configured_models_directory(self):
        configured = self.root / "volume-models"
        manager = launcher.Manager(self.root)
        with (
            patch.dict(os.environ, {"IMAGINE_MODELS_DIR": str(configured)}),
            patch("pathlib.Path.is_file", return_value=True),
        ):
            command, _, _ = manager.command("llama")
        self.assertEqual(Path(command[command.index("-m") + 1]).parent, configured)

    def test_daemon_spawn_detaches_and_adds_no_browser(self):
        process = mock.Mock(pid=1234)
        with patch.object(launcher.subprocess, "Popen", return_value=process) as popen, \
             patch.object(Path, "open", mock.mock_open()):
            pid = launcher.detach_launcher(["--daemon", "--mode", "render"])
        self.assertEqual(pid, 1234)
        command = popen.call_args.args[0]
        self.assertEqual(command[1], launcher.__file__)
        self.assertNotIn("--daemon", command)
        self.assertEqual(command[-1], "--no-browser")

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
                command + ["--rendering-only"],
                capture_output=True, text=True, timeout=10,
            )
            self.assertEqual(repeated.returncode, 0, repeated.stdout + repeated.stderr)
            self.assertIn("Imagine Studio control panel:", repeated.stdout)
            self.assertEqual(json.loads(info_path.read_text()), before)
            self.assertEqual(self.make_manager().config["mode"], "render")
            self.assertEqual(self.make_manager().config["render_host"], "0.0.0.0")
            self.assertIsNone(process.poll())
        finally:
            process.terminate()
            process.communicate(timeout=10)

    def test_panel_interface_selection_by_run_mode(self):
        config = {**self.manager.config, "render_host": "127.0.0.2", "ui_host": "127.0.0.3"}
        self.assertEqual(launcher.ControlServer.hosts({**config, "mode": "render"}), {"127.0.0.2"})
        self.assertEqual(launcher.ControlServer.hosts({**config, "mode": "web"}), {"127.0.0.3"})
        self.assertEqual(launcher.ControlServer.hosts({**config, "mode": "all"}), {"127.0.0.2", "127.0.0.3"})
        self.assertEqual(launcher.ControlServer.hosts({**config, "ui_host": "0.0.0.0"}), {"0.0.0.0"})
        self.assertEqual(launcher.ControlServer.hosts(self.manager.config), set())

    def test_panel_network_authentication_and_live_interface_changes(self):
        self.server = launcher.ControlServer(self.manager)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        config = {**self.manager.config, "mode": "render", "render_host": "127.0.0.2"}
        self.manager.save_config(config)
        self.assertEqual(set(self.server.listeners), {"127.0.0.2"})
        port = self.server.network_port
        url = f"http://127.0.0.2:{port}/#{self.server.token}"
        self.assertIn(url, self.manager.status()["panel_urls"])
        self.assertEqual(launcher.controller_request(url, "/api/status")["config"], config)
        for headers in ({"X-Launcher-Token": ""}, {"Origin": "http://evil.example"}, {"Host": f"evil.example:{port}"}):
            connection = http.client.HTTPConnection("127.0.0.2", port, timeout=5)
            default = {"X-Launcher-Token": self.server.token, "Origin": f"http://127.0.0.2:{port}"}
            connection.request("GET", "/api/status", headers={**default, **headers})
            response = connection.getresponse()
            self.assertEqual(response.status, 403)
            response.read()
            connection.close()
        wildcard = {**config, "render_host": "0.0.0.0"}
        self.assertEqual(launcher.controller_request(url, "/api/config", wildcard), wildcard)
        self.assertEqual(set(self.server.listeners), {"0.0.0.0"})
        self.assertEqual(self.server.network_port, port)
        self.assertEqual(launcher.controller_request(url, "/api/status")["config"], wildcard)
        local = {**config, "render_host": "127.0.0.1"}
        self.assertEqual(launcher.controller_request(url, "/api/config", local), local)
        self.assertEqual(self.server.listeners, {})
        self.assertFalse(launcher.listening("127.0.0.2", port))
        self.assertEqual(launcher.controller_request(self.server.origin + "/#" + self.server.token, "/api/status")["config"], local)

    def test_panel_bind_and_persistence_failures_restore_existing_interfaces(self):
        self.server = launcher.ControlServer(self.manager)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        previous = {**self.manager.config, "mode": "render", "render_host": "127.0.0.2"}
        self.manager.save_config(previous)
        port = self.server.network_port
        with self.assertRaises(launcher.UserError):
            self.manager.save_config({**previous, "render_host": "192.0.2.123"})
        self.assertEqual(self.manager.config, previous)
        self.assertEqual(self.make_manager().config, previous)
        self.assertTrue(launcher.listening("127.0.0.2", port))
        with patch.object(launcher, "write_json", side_effect=PermissionError("read-only")):
            with self.assertRaises(PermissionError):
                self.manager.save_config({**previous, "render_host": "0.0.0.0"})
        self.assertEqual(self.manager.config, previous)
        self.assertEqual(set(self.server.listeners), {"127.0.0.2"})
        self.assertTrue(launcher.listening("127.0.0.2", port))

    def cli_driver(self):
        import shutil
        scripts = self.root / "scripts"
        scripts.mkdir(exist_ok=True)
        shutil.copyfile(ROOT / "scripts" / "launcher.py", scripts / "launcher.py")
        driver = self.root / "driver.py"
        driver.write_text(
            "import importlib.util, os, sys\n"
            "from pathlib import Path\n"
            "root = Path(__file__).parent\n"
            "spec = importlib.util.spec_from_file_location('launcher', root / 'scripts' / 'launcher.py')\n"
            "app = importlib.util.module_from_spec(spec); spec.loader.exec_module(app)\n"
            f"app.PORTS.update({self.ports!r})\n"
            "def command(self, name):\n"
            "    return ([sys.executable, '-u', str(root / 'service.py'), str(root), name, "
            "str(app.PORTS[name]), self.config['model']], root, os.environ.copy())\n"
            "app.Manager.command = command\n"
            "def no_browser(*args): raise RuntimeError('terminal actions must not open a browser')\n"
            "app.webbrowser.open = no_browser\n"
            "try: app.main()\n"
            "except app.UserError as error: print(str(error), file=sys.stderr); sys.exit(1)\n"
        )
        return [sys.executable, str(driver)]

    def test_terminal_actions_work_without_a_running_controller_and_scope_groups(self):
        command = self.cli_driver()
        try:
            for mode in ("render", "web"):
                result = subprocess.run(command + ["--start", "--mode", mode], capture_output=True, text=True, timeout=15)
                self.assertEqual(result.returncode, 0, result.stderr)
            self.manager = self.make_manager()
            self.ready(launcher.NAMES)
            for action, mode, alive in (("--restart", "render", launcher.NAMES),
                                        ("--stop", "render", ("backend", "frontend")),
                                        ("--stop", "web", ())):
                before = {name: record["identity"] for name, record in self.manager.records.items()}
                result = subprocess.run(command + [action, "--mode", mode], capture_output=True, text=True, timeout=15)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.manager = self.make_manager()
                self.assertEqual({name for name in launcher.NAMES if self.manager._owned(name)}, set(alive))
                if mode == "render":
                    self.assertTrue(all(launcher.owned(before[name]) for name in ("backend", "frontend")))
            self.assertEqual(self.manager.config["mode"], "render")  # restart saved its mode; scoped stops do not change it
        finally:
            self.manager = self.make_manager()

    def test_terminal_stop_reports_unmanaged_service_without_claiming_success(self):
        command = self.cli_driver()
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", self.ports["frontend"]))
            sock.listen()
            result = subprocess.run(command + ["--stop", "--target", "frontend"],
                                    capture_output=True, text=True, timeout=10)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("cannot safely be stopped", result.stderr)
            self.assertNotIn("Stopped selected services.", result.stdout)
            self.assertTrue(launcher.listening("127.0.0.1", self.ports["frontend"]))

    def test_terminal_stop_uses_running_controller_and_waits_for_work(self):
        command = self.cli_driver()
        controller = subprocess.Popen(command + ["--no-browser"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        stopping = None
        try:
            path = self.root / "engines" / "launcher" / "control.json"
            self.wait_for(path.exists)
            url = json.loads(path.read_text())["url"]
            result = subprocess.run(command + ["--start", "--mode", "render"], capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.manager = self.make_manager()
            self.ready(("comfy", "llama"))
            (self.root / "work.json").write_text('{"comfy": true}')
            stopping = subprocess.Popen(command + ["--stop"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            self.wait_for(lambda: launcher.controller_request(url, "/api/status")["operation"]["message"].startswith("Waiting for"))
            self.assertIsNone(stopping.poll())
            (self.root / "work.json").write_text("{}")
            out, err = stopping.communicate(timeout=15)
            self.assertEqual(stopping.returncode, 0, err)
            self.assertIn("Stopped selected services.", out)
            self.manager = self.make_manager()
            self.assertFalse(any(self.manager._owned(name) for name in launcher.NAMES))
            self.assertIsNone(controller.poll())
        finally:
            if stopping and stopping.poll() is None:
                stopping.terminate()
                stopping.communicate(timeout=10)
            controller.terminate()
            controller.communicate(timeout=10)
            self.manager = self.make_manager()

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
