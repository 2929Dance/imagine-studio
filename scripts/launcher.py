"""Local-only service manager. Uses Python's standard library on Windows and Linux."""

from __future__ import annotations

import argparse
import ctypes
import hmac
import http.client
import ipaddress
import json
import logging
import os
from pathlib import Path
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
import webbrowser

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MODEL = "gemma-4-31B-it-UD-IQ2_M.gguf"
NAMES = ("llama", "comfy", "backend", "frontend")
PORTS = dict(zip(NAMES, (8080, 8188, 8000, 5173)))
LABELS = dict(zip(NAMES, ("llama.cpp", "ComfyUI", "Studio API", "Studio website")))
HEALTH = dict(zip(NAMES, ("/health", "/system_stats", "/api/jobs?limit=1", "/")))
BOOT_ID = Path("/proc/sys/kernel/random/boot_id").read_text().strip() if sys.platform == "linux" else None
log = logging.getLogger("launcher")


class UserError(Exception):
    pass


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    pending = path.with_suffix(".tmp")
    pending.write_text(json.dumps(value, indent=2), encoding="utf8")
    pending.chmod(0o600)
    pending.replace(path)


def identity(pid: int) -> dict | None:
    """Include process creation time and executable so stale/reused PIDs are never owned."""
    if os.name == "nt":
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
        kernel.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
        ]
        handle = kernel.OpenProcess(0x1000 | 0x100000, False, pid)
        if not handle:
            return None
        try:
            if kernel.WaitForSingleObject(handle, 0) != 258:
                return None
            times = [wintypes.FILETIME() for _ in range(4)]
            if not kernel.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
                return None
            buffer = ctypes.create_unicode_buffer(32768)
            size = wintypes.DWORD(len(buffer))
            if not kernel.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
                return None
            return {"pid": pid, "start": (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime,
                    "exe": buffer.value.casefold()}
        finally:
            kernel.CloseHandle(handle)
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(") ", 1)[1].split()
        if fields[0] == "Z":
            return None
        return {"pid": pid, "start": fields[19], "exe": os.readlink(f"/proc/{pid}/exe"), "boot": BOOT_ID}
    except (FileNotFoundError, ProcessLookupError, PermissionError):
        return None


def owned(record: dict | None) -> bool:
    return bool(record and identity(record["pid"]) == record)


def process_parents() -> dict[int, int]:
    if os.name == "nt":
        from ctypes import wintypes

        class Entry(ctypes.Structure):
            _fields_ = [
                ("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_size_t),
                ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", wintypes.LONG),
                ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260),
            ]

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        kernel.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
        kernel.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel.CreateToolhelp32Snapshot(2, 0)
        if handle == wintypes.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            entry = Entry()
            entry.dwSize = ctypes.sizeof(entry)
            result = {}
            more = kernel.Process32FirstW(handle, ctypes.byref(entry))
            while more:
                result[entry.th32ProcessID] = entry.th32ParentProcessID
                more = kernel.Process32NextW(handle, ctypes.byref(entry))
            return result
        finally:
            kernel.CloseHandle(handle)
    result = {}
    for path in Path("/proc").glob("[0-9]*/stat"):
        try:
            fields = path.read_text().rsplit(") ", 1)[1].split()
            result[int(path.parent.name)] = int(fields[1])
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue
    return result


def terminate(record: dict, force: bool = False) -> None:
    if not owned(record):
        return
    if os.name == "nt":
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel.OpenProcess(1 | 0x100000, False, record["pid"])
        if not handle:
            if owned(record):
                raise ctypes.WinError(ctypes.get_last_error())
            return
        try:
            if not owned(record):
                return
            if not kernel.TerminateProcess(handle, 0):
                error = ctypes.get_last_error()
                # Windows can deny a second termination while a child is already exiting.
                if kernel.WaitForSingleObject(handle, 250) != 0 and owned(record):
                    raise OSError(error, f"Could not stop process {record['pid']}: {ctypes.FormatError(error)}")
        finally:
            kernel.CloseHandle(handle)
    else:
        try:
            sig = signal.SIGKILL if force else signal.SIGTERM
            if hasattr(os, "pidfd_open") and hasattr(signal, "pidfd_send_signal"):
                descriptor = os.pidfd_open(record["pid"])
                try:
                    if owned(record):
                        signal.pidfd_send_signal(descriptor, sig)
                finally:
                    os.close(descriptor)
            elif owned(record):
                os.kill(record["pid"], sig)
        except ProcessLookupError:
            pass


def stop_tree(record: dict) -> None:
    if not owned(record):
        return
    parents = process_parents()
    pids = {record["pid"]}
    while True:
        children = {pid for pid, parent in parents.items() if parent in pids}
        if children <= pids:
            break
        pids |= children
    records = [record] + [r for pid in pids - {record["pid"]} if (r := identity(pid))]
    if not owned(record):
        return
    for child in records:
        terminate(child)
    deadline = time.monotonic() + 4
    while any(owned(child) for child in records) and time.monotonic() < deadline:
        time.sleep(0.05)
    for child in records:
        terminate(child, force=True)
    if any(owned(child) for child in records):
        raise UserError("A service could not be stopped. Check its log and permissions.")


def listening(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.25):
            return True
    except OSError:
        return False


def get_json(host: str, port: int, path: str):
    connection = http.client.HTTPConnection(host, port, timeout=1)
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        if response.status != 200:
            raise UserError(f"{path} returned HTTP {response.status}")
        return json.loads(response.read(2_000_000))
    finally:
        connection.close()


def valid_config(value: dict) -> dict:
    keys = {"mode", "render_host", "ui_host", "model"}
    if not isinstance(value, dict) or set(value) != keys:
        raise UserError("Choose a run mode, network access and a model.")
    if value["mode"] not in ("all", "render", "web"):
        raise UserError("Choose Everything, Rendering only or Web only.")
    for field in ("render_host", "ui_host"):
        try:
            if not isinstance(value[field], str):
                raise ValueError
            address = ipaddress.ip_address(value[field])
            if address.version != 4:
                raise ValueError
        except (ValueError, TypeError):
            raise UserError("Use an IPv4 listen address, such as 127.0.0.1 or 0.0.0.0.") from None
    model = value["model"]
    if not isinstance(model, str) or not model.lower().endswith(".gguf") or "/" in model or "\\" in model:
        raise UserError("Choose a GGUF filename from backend/models, not a path.")
    return {key: value[key] for key in keys}


class Manager:
    def __init__(self, root: Path = ROOT):
        self.root = root
        self.state_dir = root / "engines" / "launcher"
        self.logs = root / "engines" / "logs"
        self.lock = threading.RLock()
        self.processes: dict[str, subprocess.Popen] = {}
        self.records = self._read("processes.json", {})
        self.config = valid_config(self._read("settings.json", {
            "mode": "all", "render_host": "127.0.0.1",
            "ui_host": "0.0.0.0" if (root / ".listen").exists() else "127.0.0.1", "model": DEFAULT_MODEL,
        }))
        self.operation = {"active": False, "message": "Choose what to run, then click Start.", "error": None}
        self.cancel = threading.Event()
        self.thread: threading.Thread | None = None

    def _read(self, name, default):
        path = self.state_dir / name
        return json.loads(path.read_text(encoding="utf8")) if path.exists() else default

    def save_config(self, value):
        config = valid_config(value)
        with self.lock:
            if self.operation["active"]:
                raise UserError("Wait for the current action to finish or cancel it before saving.")
            write_json(self.state_dir / "settings.json", config)
            self.config = config
        return config

    def names(self):
        return NAMES if self.config["mode"] == "all" else NAMES[:2] if self.config["mode"] == "render" else NAMES[2:]

    def host(self, name, *, running=True):
        config = self.records.get(name, {}).get("config", self.config) if running else self.config
        host = config["render_host"] if name in NAMES[:2] else config["ui_host"] if name == "frontend" else "127.0.0.1"
        return "127.0.0.1" if host == "0.0.0.0" else host

    def _owned(self, name):
        process = self.processes.get(name)
        if process is not None:
            process.poll()  # reap exited children before checking their identities
        return owned(self.records.get(name, {}).get("identity"))

    def command(self, name):
        root, config = self.root, self.config
        windows = os.name == "nt"
        env = os.environ.copy()
        env["UV_LINK_MODE"] = "copy"
        env["PYTHONUTF8"] = "1"
        if name == "llama":
            model = root / "backend" / "models" / config["model"]
            if not model.is_file():
                raise UserError(f"LLM model not found: {model}. Download it first or choose another GGUF.")
            command = [str(root / "engines" / "llama.cpp" / ("llama-server.exe" if windows else "llama-server")),
                       "-m", str(model), "-ngl", "999", "-fa", "on", "-c", "3072", "-np", "1",
                       "-b", "2048", "-ub", "512", "-ctk", "q8_0", "-ctv", "q8_0", "-t", "8", "-tb", "16",
                       "--jinja", "--reasoning", "off", "--temp", "1.0", "--top-k", "64", "--top-p", "0.95",
                       "--min-p", "0", "--repeat-penalty", "1.0", "-n", "2800", "--no-context-shift",
                       "--slots", "--host", config["render_host"], "--port", str(PORTS[name])]
            directory = root
        elif name == "comfy":
            directory = root / "engines" / "ComfyUI"
            python = directory / ".venv" / ("Scripts/python.exe" if windows else "bin/python")
            command = [str(python), "-X", "utf8", "main.py", "--port", str(PORTS[name]),
                       "--listen", config["render_host"], "--disable-auto-launch", "--preview-method", "auto"]
        elif name == "backend":
            directory = root / "backend"
            env["IMAGINE_WEB_ONLY"] = "true" if config["mode"] == "web" else "false"
            command = ["uv", "run", "--link-mode=copy", "uvicorn", "app.main:app", "--port", str(PORTS[name])]
        else:
            directory = root / "frontend"
            node = shutil.which("node")
            if not node and windows:
                candidate = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "nodejs" / "node.exe"
                if candidate.is_file():
                    node = str(candidate)
            # A double-clicked Linux desktop launcher may not inherit nvm's PATH.
            if not windows:
                nvm = Path(os.environ.get("NVM_DIR", str(Path.home() / ".nvm")))
                version = root / ".nvmrc"
                if version.exists():
                    wanted = version.read_text().strip().removeprefix("v")
                    candidates = [
                        path for path in (nvm / "versions" / "node").glob("v*")
                        if all(part.isdigit() for part in path.name[1:].split("."))
                        and (path.name[1:] == wanted or path.name[1:].startswith(wanted + "."))
                        and (path / "bin" / "node").is_file()
                    ]
                    if candidates:
                        newest = max(candidates, key=lambda path: tuple(int(part) for part in path.name[1:].split(".")))
                        node = str(newest / "bin" / "node")
            if not node:
                raise UserError("Node.js is missing. Run web setup or install Node.js 22.12+.")
            check = subprocess.run([node, "-p", "process.versions.node"], capture_output=True, text=True, timeout=5,
                                   creationflags=subprocess.CREATE_NO_WINDOW if windows else 0)
            parts = check.stdout.strip().split(".")
            if check.returncode or len(parts) != 3 or not (int(parts[0]) >= 23 or
                    int(parts[0]) == 22 and int(parts[1]) >= 12 or int(parts[0]) == 20 and int(parts[1]) >= 19):
                raise UserError("Node.js is too old for Studio. Run web setup or install Node.js 22.12+.")
            vite = directory / "node_modules" / "vite" / "bin" / "vite.js"
            if not vite.is_file():
                raise UserError("Website dependencies are missing. Run web setup first.")
            if config["ui_host"] != "127.0.0.1":
                env["IMAGINE_LISTEN_ALL"] = "1"
            else:
                env.pop("IMAGINE_LISTEN_ALL", None)
            command = [node, str(vite), "--host", config["ui_host"], "--port", str(PORTS[name]), "--strictPort"]
        if not directory.is_dir() or not (Path(command[0]).is_file() or shutil.which(command[0])):
            raise UserError(f"{LABELS[name]} is not installed. Run the setup script on this computer first.")
        return command, directory, env

    def start_service(self, name):
        with self.lock:
            if self._owned(name):
                return
            if listening(self.host(name, running=False), PORTS[name]):
                raise UserError(f"{LABELS[name]} port {PORTS[name]} is already in use by a process outside this manager. "
                                "Stop it in its original terminal once, then start it here.")
            command, directory, env = self.command(name)
            self.logs.mkdir(parents=True, exist_ok=True)
            with (self.logs / f"{name}.out.log").open("ab") as out, (self.logs / f"{name}.err.log").open("ab") as err:
                process = subprocess.Popen(command, cwd=directory, env=env, stdin=subprocess.DEVNULL,
                                           stdout=out, stderr=err, start_new_session=os.name != "nt",
                                           creationflags=(subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW)
                                           if os.name == "nt" else 0)
            self.processes[name] = process
            record = identity(process.pid)
            if record is None:
                code = process.poll()
                raise UserError(f"{LABELS[name]} exited during startup ({code}). Open its logs for details.")
            self.records[name] = {"identity": record, "config": dict(self.config), "started": time.time()}
            write_json(self.state_dir / "processes.json", self.records)

    def busy_reason(self, names):
        # Inspect actual rendering services too: a remote web backend may own the queue.
        checks = []
        if "backend" in names and self._owned("backend"):
            checks.append(("backend", "/api/jobs?limit=200", lambda data: any(
                job["status"] in ("queued", "running") for job in data)))
        if any(name in names for name in ("llama", "comfy", "backend")) and self._owned("comfy"):
            checks.append(("comfy", "/queue", lambda data: bool(data["queue_running"] or data["queue_pending"])))
        if any(name in names for name in ("llama", "comfy", "backend")) and self._owned("llama"):
            checks.append(("llama", "/slots", lambda data: any(slot["is_processing"] for slot in data)))
        for name, path, busy in checks:
            try:
                if busy(get_json(self.host(name), PORTS[name], path)):
                    return f"Waiting for {LABELS[name]} to finish active or queued work."
            except (OSError, ValueError, KeyError, TypeError, UserError, http.client.HTTPException) as e:
                if self._owned(name):
                    return f"Waiting: cannot confirm {LABELS[name]} is idle ({e}). Check its logs, or cancel this action."
        return None

    def action(self, action, target):
        if action not in ("start", "stop", "restart") or target not in (*NAMES, "selected"):
            raise UserError("Choose a service and Start, Stop or Restart.")
        with self.lock:
            if self.operation["active"]:
                raise UserError("Another action is in progress. Wait or cancel it first.")
            names = tuple(self.names()) if target == "selected" else (target,)
            self.cancel.clear()
            self.operation = {"active": True, "message": "Preparing to " + action + "...", "error": None}
            self.thread = threading.Thread(target=self._perform, args=(action, names), daemon=True)
            self.thread.start()

    def _perform(self, action, names):
        try:
            if action != "start":
                while reason := self.busy_reason(names):
                    with self.lock:
                        self.operation["message"] = reason
                    if self.cancel.wait(1):
                        return
                for name in reversed(NAMES):
                    if name in names and self._owned(name):
                        if self.cancel.is_set():
                            return
                        with self.lock:
                            self.operation["message"] = f"Stopping {LABELS[name]}..."
                        host = self.host(name)
                        stop_tree(self.records[name]["identity"])
                        process = self.processes.get(name)
                        if process is not None:
                            process.wait(timeout=5)
                        # The OS may still be releasing sockets after the process identity disappears.
                        deadline = time.monotonic() + 3
                        while listening(host, PORTS[name]) and time.monotonic() < deadline:
                            time.sleep(0.05)
                        if listening(host, PORTS[name]):
                            raise UserError(f"{LABELS[name]}'s port is still occupied after stopping. Check its logs.")
                        with self.lock:
                            self.records.pop(name, None)
                            write_json(self.state_dir / "processes.json", self.records)
            if action != "stop":
                for name in NAMES:
                    if name in names:
                        if self.cancel.is_set():
                            return
                        with self.lock:
                            self.operation["message"] = f"Starting {LABELS[name]}..."
                        self.start_service(name)
            with self.lock:
                self.operation["message"] = "Done. Services may still be loading; watch their status below."
        except (OSError, UserError, subprocess.SubprocessError) as e:
            log.exception("Service action failed")
            with self.lock:
                self.operation["error"] = str(e)
                self.operation["message"] = "Action failed. Services already started are left running."
        finally:
            with self.lock:
                if self.cancel.is_set():
                    self.operation["message"] = "Action canceled. Services already started or stopped are unchanged."
                self.operation["active"] = False

    def status(self):
        with self.lock:
            configs = dict(self.config)
            operation = dict(self.operation)
            services = []
            for name in NAMES:
                managed = self._owned(name)
                host = self.host(name) if managed else self.host(name, running=False)
                services.append({"id": name, "label": LABELS[name], "port": PORTS[name], "host": host,
                                 "managed": managed, "state": "starting" if managed else "stopped",
                                 "changed": managed and any(
                                     self.records[name]["config"].get(key) != self.config[key]
                                     for key in (("render_host", "model") if name == "llama" else
                                                 ("render_host",) if name == "comfy" else
                                                 ("mode",) if name == "backend" else ("ui_host",))),
                                 "exit_code": self.processes[name].returncode if name in self.processes else None,
                                 "previous": name in self.records})
        # Do not hold the lifecycle lock during slow HTTP probes.
        for service in services:
            if service["managed"]:
                connection = http.client.HTTPConnection(service["host"], service["port"], timeout=0.4)
                try:
                    connection.request("GET", HEALTH[service["id"]])
                    response = connection.getresponse()
                    service["state"] = "ready" if response.status == 200 else "loading"
                except (OSError, http.client.HTTPException):
                    service["state"] = "starting"
                finally:
                    connection.close()
            elif listening(service["host"], service["port"]):
                service["state"] = "external"
            elif service["previous"]:
                service["state"] = "exited"
        try:
            addresses = sorted({entry[4][0] for entry in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
                                if not entry[4][0].startswith("127.")})
        except socket.gaierror:
            addresses = []
        models = sorted(p.name for p in (self.root / "backend" / "models").glob("*.gguf"))
        return {"config": configs, "services": services, "operation": operation, "addresses": addresses,
                "models": models, "root": str(self.root)}

    def tail(self, name):
        if name not in NAMES:
            raise UserError("Unknown service.")
        result = {}
        for stream in ("out", "err"):
            path = self.logs / f"{name}.{stream}.log"
            if path.exists():
                with path.open("rb") as file:
                    file.seek(max(0, path.stat().st_size - 24000))
                    result[stream] = file.read(24000).decode("utf8", errors="replace")
            else:
                result[stream] = "No log yet."
        return result


class ControlServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, manager: Manager, port=0):
        self.manager = manager
        self.token = secrets.token_urlsafe(32)
        super().__init__(("127.0.0.1", port), Handler)
        self.origin = f"http://127.0.0.1:{self.server_port}"


class Handler(BaseHTTPRequestHandler):
    server: ControlServer

    def log_message(self, format, *args):
        log.info(format, *args)

    def reply(self, status, data, content_type="application/json"):
        body = json.dumps(data).encode() if content_type == "application/json" else data
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; "
                         "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(body)

    def authorized(self):
        # Exact Host and Origin checks block DNS rebinding and cross-site local process control.
        if self.headers.get("Host") != urlsplit(self.server.origin).netloc:
            return False
        origin = self.headers.get("Origin")
        if origin is not None and origin != self.server.origin:
            return False
        return hmac.compare_digest(self.headers.get("X-Launcher-Token", ""), self.server.token)

    def do_GET(self):
        path = urlsplit(self.path).path
        if self.headers.get("Host") != urlsplit(self.server.origin).netloc:
            self.reply(403, {"error": "Open the launcher using its local URL."})
            return
        assets = {"/": ("index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript"),
                  "/style.css": ("style.css", "text/css")}
        if path in assets:
            name, mime = assets[path]
            self.reply(200, (Path(__file__).parent / "launcher_ui" / name).read_bytes(), mime)
            return
        if not self.authorized():
            self.reply(403, {"error": "Reopen the launcher to reconnect securely."})
            return
        try:
            if path == "/api/status":
                self.reply(200, self.server.manager.status())
            elif path.startswith("/api/logs/"):
                self.reply(200, self.server.manager.tail(path.rsplit("/", 1)[1]))
            else:
                self.reply(404, {"error": "Not found"})
        except UserError as e:
            self.reply(400, {"error": str(e)})
        except OSError as e:
            log.exception("Cannot read launcher status")
            self.reply(500, {"error": str(e)})

    def do_POST(self):
        if not self.authorized() or self.headers.get("Content-Type") != "application/json":
            self.reply(403, {"error": "Reopen the launcher to reconnect securely."})
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if size < 0 or size > 8192:
                raise UserError("Request is too large.")
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                raise UserError("Expected an object.")
            if self.path == "/api/config":
                self.reply(200, self.server.manager.save_config(body))
            elif self.path == "/api/action":
                self.server.manager.action(body.get("action"), body.get("target"))
                self.reply(202, {"ok": True})
            elif self.path == "/api/cancel":
                self.server.manager.cancel.set()
                self.reply(200, {"ok": True})
            else:
                self.reply(404, {"error": "Not found"})
        except (ValueError, UserError) as e:
            self.reply(400, {"error": str(e)})
        except OSError as e:
            log.exception("Cannot save launcher configuration")
            self.reply(500, {"error": str(e)})


def main():
    parser = argparse.ArgumentParser(description="Open Imagine Studio's local service control panel. "
                                     "Choose services and network access in the browser; no command flags needed.")
    parser.add_argument("--no-browser", action="store_true", help="Print the local panel URL without opening a browser.")
    parser.add_argument("--mode", "-Mode", choices=("all", "render", "web"), help="Select an initial run mode.")
    parser.add_argument("--render-host", "-RenderHost", help="Initial rendering listen address (or choose it in the panel).")
    parser.add_argument("--listen-all", "-ListenAll", action="store_true", help="Initially allow network access to the website.")
    parser.add_argument("--model", "-Model", help="Initial GGUF filename.")
    parser.add_argument("--action", choices=("stop", "restart"), help="Open the panel; services still require a button click.")
    args = parser.parse_args()
    manager = Manager()
    manager.state_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=manager.state_dir / "controller.log", level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    # A filesystem lock is held for the lifetime of the controller, including across simultaneous launches.
    with (manager.state_dir / "controller.lock").open("a+b") as lockfile:
        try:
            if os.name == "nt":
                import msvcrt
                lockfile.seek(0)
                if lockfile.read(1) == b"":
                    lockfile.write(b"0")
                    lockfile.flush()
                lockfile.seek(0)
                msvcrt.locking(lockfile.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lockfile, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            info = manager._read("control.json", {})
            if not owned(info.get("identity")):
                raise UserError("The launcher is already starting. Please try again in a moment.")
            url = info["url"]
            config = dict(manager.config)
            for key in ("mode", "render_host", "model"):
                if (value := getattr(args, key)) is not None:
                    config[key] = value
            if args.listen_all:
                config["ui_host"] = "0.0.0.0"
            if config != manager.config:
                endpoint = urlsplit(url)
                connection = http.client.HTTPConnection(endpoint.hostname, endpoint.port, timeout=5)
                try:
                    connection.request("POST", "/api/config", body=json.dumps(valid_config(config)),
                                       headers={"X-Launcher-Token": endpoint.fragment, "Content-Type": "application/json"})
                    response = connection.getresponse()
                    result = json.loads(response.read())
                    if response.status != 200:
                        raise UserError(result.get("error", "Could not update the running launcher."))
                finally:
                    connection.close()
            if args.action:
                url = url.replace("/#", f"/?intent={args.action}#")
            print(f"Imagine Studio control panel: {url}", flush=True)
            if not args.no_browser:
                webbrowser.open(url)
            return
        config = dict(manager.config)
        for key in ("mode", "render_host", "model"):
            if (value := getattr(args, key)) is not None:
                config[key] = value
        if args.listen_all:
            config["ui_host"] = "0.0.0.0"
        if config != manager.config:
            manager.save_config(config)
        server = ControlServer(manager)
        url = server.origin + "/#" + server.token
        write_json(manager.state_dir / "control.json", {"identity": identity(os.getpid()), "url": url})
        if args.action:
            url = url.replace("/#", f"/?intent={args.action}#")
        print(f"Imagine Studio control panel: {url}", flush=True)
        print("Closing this controller leaves managed services running. Reopen the launcher to manage them.", flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        try:
            server.serve_forever(poll_interval=0.25)
        except KeyboardInterrupt:
            print("\nControl panel closed. Services are still running.", flush=True)
        finally:
            manager.cancel.set()
            if manager.thread:
                manager.thread.join(timeout=8)
            server.server_close()
            (manager.state_dir / "control.json").unlink(missing_ok=True)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, UserError) as error:
        print(f"Launcher: {error}", file=sys.stderr)
        sys.exit(1)
