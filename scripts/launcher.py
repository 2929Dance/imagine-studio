"""Service manager for Windows and Linux, sharing the selected service interfaces."""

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
# info is the capability subset of the Studio API that runs on the rendering computer.
RENDER_NAMES = ("llama", "comfy", "info")
WEB_NAMES = ("backend", "frontend")
NAMES = RENDER_NAMES + WEB_NAMES
PORTS = dict(zip(NAMES, (
    int(os.environ.get("IMAGINE_LLAMA_PORT", "8080")),
    int(os.environ.get("IMAGINE_COMFY_PORT", "8188")),
    int(os.environ.get("IMAGINE_RENDER_INFO_PORT", "8190")),
    int(os.environ.get("IMAGINE_BACKEND_PORT", "8000")),
    int(os.environ.get("IMAGINE_FRONTEND_PORT", "5173")),
)))
LABELS = dict(zip(NAMES, ("llama.cpp", "ComfyUI", "Render info", "Studio API", "Studio website")))
HEALTH = dict(zip(NAMES, ("/health", "/api/system_stats", "/health", "/api/jobs?limit=1", "/")))
RESTART_KEYS = {
    "llama": ("render_host", "model", "llm_gpu_layers", "llm_kv_offload", "low_vram_mode"),
    "comfy": ("render_host",),
    "info": ("render_host", "low_vram_mode"),
    "backend": ("mode", "low_vram_mode"),
    "frontend": ("ui_host",),
}


def group_names(mode: str) -> tuple[str, ...]:
    if mode == "all":
        return NAMES
    if mode == "render":
        return RENDER_NAMES
    if mode == "web":
        return WEB_NAMES
    raise UserError("Choose Everything, Rendering only or Web only.")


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


def local_addresses():
    addresses = set()
    try:
        addresses.update(entry[4][0] for entry in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET))
    except socket.gaierror as error:
        log.debug("Hostname does not resolve to local addresses: %s", error)
    if sys.platform == "linux":
        import fcntl
        import struct

        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            for _, name in socket.if_nameindex():
                try:
                    result = fcntl.ioctl(probe.fileno(), 0x8915, struct.pack("256s", name.encode()[:15]))
                    addresses.add(socket.inet_ntoa(result[20:24]))
                except OSError as error:
                    log.debug("No IPv4 address for interface %s: %s", name, error)
    return sorted(address for address in addresses if not address.startswith("127."))


def valid_config(value: dict) -> dict:
    keys = {"mode", "render_host", "ui_host", "model", "llm_gpu_layers", "llm_kv_offload", "low_vram_mode"}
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
        raise UserError("Choose a GGUF filename from models/, not a path.")
    if isinstance(value["llm_gpu_layers"], bool) or not isinstance(value["llm_gpu_layers"], int) or not 0 <= value["llm_gpu_layers"] <= 999:
        raise UserError("LLM GPU layers must be a whole number from 0 to 999.")
    if not isinstance(value["llm_kv_offload"], bool):
        raise UserError("Choose where to keep the LLM KV cache.")
    if not isinstance(value["low_vram_mode"], bool):
        raise UserError("Low VRAM mode must be on or off.")
    return {key: value[key] for key in keys}


def storage_dir(root: Path, name: str) -> Path:
    if configured := os.environ.get(f"IMAGINE_{name.upper()}_DIR"):
        return Path(configured)
    return root / name


def detach_launcher(argv: list[str]) -> int:
    child_args = [arg for arg in argv if arg not in ("--daemon", "-Daemon")]
    if "--no-browser" not in child_args:
        child_args.append("--no-browser")
    log_dir = ROOT / "engines" / "launcher"
    log_dir.mkdir(parents=True, exist_ok=True)
    with (log_dir / "daemon.log").open("ab") as stream:
        kwargs = {"stdin": subprocess.DEVNULL, "stdout": stream, "stderr": subprocess.STDOUT, "cwd": ROOT}
        if os.name == "nt":
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
        else:
            kwargs["start_new_session"] = True
        return subprocess.Popen([sys.executable, __file__, *child_args], **kwargs).pid


class Manager:
    def __init__(self, root: Path = ROOT):
        self.root = root
        self.state_dir = root / "engines" / "launcher"
        self.logs = root / "engines" / "logs"
        self.lock = threading.RLock()
        self.processes: dict[str, subprocess.Popen] = {}
        self.records = self._read("processes.json", {})
        defaults = {
            "mode": "all", "render_host": "127.0.0.1",
            "ui_host": "0.0.0.0" if (root / ".listen").exists() else "127.0.0.1", "model": DEFAULT_MODEL,
            "llm_gpu_layers": 999, "llm_kv_offload": True, "low_vram_mode": False,
        }
        self.config = valid_config({**defaults, **self._read("settings.json", defaults)})
        self.operation = {"active": False, "message": "Choose what to run, then click Start.", "error": None}
        self.cancel = threading.Event()
        self.thread: threading.Thread | None = None
        self.panel: ControlServer | None = None

    def _read(self, name, default):
        path = self.state_dir / name
        return json.loads(path.read_text(encoding="utf8")) if path.exists() else default

    def save_config(self, value):
        config = valid_config(value)
        with self.lock:
            if self.operation["active"]:
                raise UserError("Wait for the current action to finish or cancel it before saving.")
            if self.panel:
                self.panel.rebind(config)
            try:
                write_json(self.state_dir / "settings.json", config)
            except OSError:
                if self.panel:
                    self.panel.rebind(self.config)
                raise
            self.config = config
        return config

    def names(self):
        return group_names(self.config["mode"])

    def host(self, name, *, running=True):
        config = self.records.get(name, {}).get("config", self.config) if running else self.config
        host = config["render_host"] if name in RENDER_NAMES else config["ui_host"] if name == "frontend" else "127.0.0.1"
        return "127.0.0.1" if host == "0.0.0.0" else host

    def _owned(self, name):
        process = self.processes.get(name)
        if process is not None:
            process.poll()  # reap exited children before checking their identities
        return owned(self.records.get(name, {}).get("identity"))

    def command(self, name):
        root, config = self.root, self.config
        engines_dir = Path(os.environ.get("IMAGINE_ENGINES_DIR", str(root / "engines")))
        models_dir = storage_dir(root, "models")
        context_size = int(os.environ.get("IMAGINE_LLM_CONTEXT_SIZE", "3072"))
        threads = int(os.environ.get("IMAGINE_LLM_THREADS", "8"))
        batch_size = int(os.environ.get("IMAGINE_LLM_BATCH_SIZE", "2048"))
        ubatch_size = int(os.environ.get("IMAGINE_LLM_UBATCH_SIZE", "512"))
        windows = os.name == "nt"
        env = os.environ.copy()
        env["UV_LINK_MODE"] = "copy"
        env["PYTHONUTF8"] = "1"
        if name == "llama":
            model = models_dir / config["model"]
            if not model.is_file():
                raise UserError(f"LLM model not found: {model}. Download it first or choose another GGUF.")
            command = [str(engines_dir / "llama.cpp" / ("llama-server.exe" if windows else "llama-server")),
                       "-m", str(model), "-ngl", str(config["llm_gpu_layers"]), "-fa", "on", "-c", str(context_size), "-np", "1",
                       "-b", str(batch_size), "-ub", str(ubatch_size), "-ctk", "q8_0", "-ctv", "q8_0", "-t", str(threads), "-tb", str(threads),
                       "--jinja", "--temp", "1.0", "--top-k", "64", "--top-p", "0.95",
                       "--min-p", "0", "--repeat-penalty", "1.0", "-n", "2800", "--no-context-shift",
                       "--slots", "--host", config["render_host"], "--port", str(PORTS[name])]
            # Muse has no reasoning-off mode; --reasoning off leaves the answer in reasoning_content.
            if "muse-glimmer" in config["model"].lower():
                command.extend(["--reasoning", "on", "--reasoning-effort", "low"])
            else:
                command.extend(["--reasoning", "off"])
            # Runtime refusal projection for the UD IQ2_XXS trial; stock llama.cpp only adds control vectors.
            cvec = models_dir / "Muse-Glimmer-1.5-30B-refusal-direction.gguf"
            if (
                "muse-glimmer" in config["model"].lower()
                and "ud-iq2_xxs" in config["model"].lower()
                and cvec.is_file()
            ):
                # --control-vector-scaled splits on ':', which breaks Windows drive letters.
                command.extend([
                    "--control-vector", str(cvec),
                    "--cvec-mode", "project",
                    "--control-vector-layer-range", "1", "51",
                ])
            if not config["llm_kv_offload"]:
                command.append("--no-kv-offload")
            # Unload GGUF (+ KV) after a short idle so ComfyUI can take the GPU; the next enhance reloads it.
            if config["low_vram_mode"]:
                idle = os.environ.get("IMAGINE_LLM_SLEEP_IDLE_SECONDS", "1")
                command.extend(["--sleep-idle-seconds", str(int(idle))])
            directory = root
        elif name == "comfy":
            directory = engines_dir / "ComfyUI"
            python = directory / ".venv" / ("Scripts/python.exe" if windows else "bin/python")
            command = [str(python), "-X", "utf8", "main.py", "--port", str(PORTS[name]),
                       "--listen", config["render_host"], "--disable-auto-launch", "--preview-method", "auto"]
        elif name == "info":
            directory = root / "backend"
            env["IMAGINE_LOW_VRAM"] = "true" if config["low_vram_mode"] else "false"
            command = ["uv", "run", "--link-mode=copy", "uvicorn", "app.render_info:app",
                       "--host", config["render_host"], "--port", str(PORTS[name])]
        elif name == "backend":
            directory = root / "backend"
            env["IMAGINE_WEB_ONLY"] = "true" if config["mode"] == "web" else "false"
            # Fallback only. While Render info answers, the Studio API follows that report.
            env["IMAGINE_LOW_VRAM"] = "true" if config["low_vram_mode"] else "false"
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
        if any(name in names for name in ("llama", "comfy", "backend")) and self._owned("backend"):
            checks.append(("backend", "/api/jobs?limit=200", lambda data: any(
                job["status"] in ("queued", "running") for job in data)))
        if any(name in names for name in ("llama", "comfy", "backend")) and self._owned("comfy"):
            checks.append(("comfy", "/api/queue", lambda data: bool(data["queue_running"] or data["queue_pending"])))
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

    def action(self, action, target, mode=None):
        if action not in ("start", "stop", "restart") or target not in (*NAMES, "selected"):
            raise UserError("Choose a service and Start, Stop or Restart.")
        if mode is not None and mode not in ("all", "render", "web"):
            raise UserError("Choose Everything, Rendering only or Web only.")
        with self.lock:
            if self.operation["active"]:
                raise UserError("Another action is in progress. Wait or cancel it first.")
            selected = group_names(mode) if mode else self.names()
            names = tuple(selected) if target == "selected" else (target,)
            self.cancel.clear()
            self.operation = {"active": True, "message": "Preparing to " + action + "...", "error": None}
            self.thread = threading.Thread(target=self._perform, args=(action, names), daemon=True)
            self.thread.start()

    def _perform(self, action, names):
        try:
            if action != "start":
                for name in names:
                    if not self._owned(name) and listening(self.host(name, running=False), PORTS[name]):
                        raise UserError(f"{LABELS[name]} is running outside this manager; it cannot safely be stopped here.")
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
                self.operation["message"] = ("Stopped selected services." if action == "stop" else
                                             "Started services. They may still be loading; watch their status below.")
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
                record_config = self.records[name]["config"] if managed else self.config
                services.append({"id": name, "label": LABELS[name], "port": PORTS[name], "host": host,
                                 "listen_host": "127.0.0.1" if name == "backend" else record_config.get(
                                     "render_host" if name in RENDER_NAMES else "ui_host", "127.0.0.1"),
                                 "managed": managed, "state": "starting" if managed else "stopped",
                                 "changed": managed and any(
                                     self.records[name]["config"].get(key) != self.config[key]
                                     for key in RESTART_KEYS[name]),
                                 "exit_code": self.processes[name].returncode if name in self.processes else None,
                                 "previous": name in self.records})
        # Do not hold the lifecycle lock during slow HTTP probes.
        for service in services:
            if service["managed"]:
                connection = http.client.HTTPConnection(service["host"], service["port"], timeout=0.4)
                try:
                    connection.request("GET", HEALTH[service["id"]])
                    response = connection.getresponse()
                    response.read()
                    if response.status == 200:
                        service["state"] = "ready"
                    elif service["id"] == "llama":
                        # Sleeping llama-server is still up; some builds report non-200 on /health while unloaded.
                        props = http.client.HTTPConnection(service["host"], service["port"], timeout=0.4)
                        try:
                            props.request("GET", "/props")
                            payload = json.loads(props.getresponse().read().decode("utf-8", "replace"))
                            service["state"] = "ready" if isinstance(payload, dict) and payload.get("is_sleeping") else "loading"
                        except (OSError, http.client.HTTPException, UnicodeError, json.JSONDecodeError, TypeError):
                            service["state"] = "loading"
                        finally:
                            props.close()
                    else:
                        service["state"] = "loading"
                except (OSError, http.client.HTTPException):
                    service["state"] = "starting"
                finally:
                    connection.close()
            elif listening(service["host"], service["port"]):
                service["state"] = "external"
            elif service["previous"]:
                service["state"] = "exited"
        addresses = local_addresses()
        models_dir = storage_dir(self.root, "models")
        models = sorted(p.name for p in models_dir.glob("*.gguf"))
        return {"config": configs, "services": services, "operation": operation, "addresses": addresses,
                "models": models, "root": str(self.root),
                "panel_urls": self.panel.urls(addresses) if self.panel else []}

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

    def __init__(self, manager: Manager, port=0, *, host="127.0.0.1", primary=None):
        self.manager = manager
        self.primary = primary or self
        self.token = primary.token if primary else secrets.token_urlsafe(32)
        self.listeners: dict[str, ControlServer] = {}
        self.network_port = 0
        super().__init__((host, port), Handler)
        self.origin = f"http://{host}:{self.server_port}"
        if primary is None:
            try:
                self.rebind(manager.config)
            except (OSError, UserError):
                super().server_close()
                raise
            manager.panel = self

    @staticmethod
    def hosts(config):
        hosts = ({config["render_host"]} if config["mode"] == "render" else
                 {config["ui_host"]} if config["mode"] == "web" else
                 {config["render_host"], config["ui_host"]})
        return {"0.0.0.0"} if "0.0.0.0" in hosts else hosts - {"127.0.0.1"}

    def _close_listeners(self):
        for server in self.listeners.values():
            server.shutdown()
            server.server_close()
        self.listeners.clear()

    def _listen(self, hosts):
        for host in sorted(hosts):
            server = ControlServer(self.manager, self.network_port, host=host, primary=self)
            self.network_port = server.server_port
            self.listeners[host] = server
            threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True).start()

    def rebind(self, config):
        hosts = self.hosts(config)
        previous = set(self.listeners)
        if hosts == previous:
            return
        self._close_listeners()
        try:
            self._listen(hosts)
        except OSError as error:
            self._close_listeners()
            try:
                self._listen(previous)
            except OSError as restore_error:
                log.exception("Could not restore control panel listeners")
                raise UserError(f"Could not change panel interfaces ({error}) or restore them ({restore_error}). "
                                "The panel is still accessible using its local launcher URL.") from restore_error
            raise UserError(f"Could not listen on the selected interface: {error}. Settings were not saved.") from error

    def urls(self, addresses):
        urls = [self.origin + "/#" + self.token]
        for host in sorted(self.listeners):
            for address in addresses if host == "0.0.0.0" else [host]:
                urls.append(f"http://{address}:{self.network_port}/#{self.token}")
        return urls

    def server_close(self):
        if self.primary is self:
            self._close_listeners()
            if self.manager.panel is self:
                self.manager.panel = None
        super().server_close()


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
        # Match the actual local socket address, not arbitrary DNS names, to block rebinding.
        if not self.valid_host():
            return False
        origin = self.headers.get("Origin")
        if origin is not None and origin != f"http://{self.headers['Host']}":
            return False
        return hmac.compare_digest(self.headers.get("X-Launcher-Token", "").encode(), self.server.token.encode())

    def valid_host(self):
        host, port = self.connection.getsockname()[:2]
        return self.headers.get("Host") == f"{host}:{port}"

    def do_GET(self):
        path = urlsplit(self.path).path
        if not self.valid_host():
            self.reply(403, {"error": "Open the panel using an IP address from its connection links."})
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
                self.server.manager.action(body.get("action"), body.get("target"), body.get("mode"))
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


def controller_request(url, path, body=None):
    endpoint = urlsplit(url)
    connection = http.client.HTTPConnection(endpoint.hostname, endpoint.port, timeout=10)
    try:
        connection.request("POST" if body is not None else "GET", path,
                           body=json.dumps(body) if body is not None else None,
                           headers={"X-Launcher-Token": endpoint.fragment, "Content-Type": "application/json"})
        response = connection.getresponse()
        result = json.loads(response.read())
        if response.status >= 400:
            raise UserError(result.get("error", f"Controller returned HTTP {response.status}"))
        return result
    finally:
        connection.close()


def wait_for_action(status, cancel):
    previous = None
    try:
        while True:
            operation = status()
            if operation["message"] != previous:
                print(operation["message"], flush=True)
                previous = operation["message"]
            if not operation["active"]:
                if operation["error"]:
                    raise UserError(operation["error"])
                return
            time.sleep(0.2)
    except KeyboardInterrupt:
        cancel()
        print("Canceling pending action. Work already running will not be interrupted.", flush=True)


def main():
    parser = argparse.ArgumentParser(description="Open Imagine Studio's service control panel. "
                                     "Choose services and network access in the browser; no command flags needed.")
    parser.add_argument("--no-browser", action="store_true", help="Print panel URLs without opening a browser.")
    parser.add_argument("--daemon", "-Daemon", action="store_true",
                        help="Detach the launcher and leave it running in the background.")
    parser.add_argument("--headless", action="store_true",
                        help="Keep a rendering supervisor running in the foreground without opening a browser.")
    parser.add_argument("--mode", "-Mode", choices=("all", "render", "web"),
                        help="Select a run mode, or scope a terminal action to that group.")
    parser.add_argument("--render-host", "-RenderHost", help="Initial rendering listen address (or choose it in the panel).")
    parser.add_argument("--listen-all", "-ListenAll", action="store_true", help="Initially allow network access to the website.")
    parser.add_argument("--rendering-only", "-RenderingOnly", action="store_true",
                        help="Select Rendering only and initially listen on all interfaces unless overridden.")
    parser.add_argument("--model", "-Model", help="Initial GGUF filename.")
    parser.add_argument("--llm-gpu-layers", type=int, help="Initial llama.cpp GPU layer count (0=CPU only, 999=all).")
    llm_kv = parser.add_mutually_exclusive_group()
    llm_kv.add_argument("--llm-kv-offload", dest="llm_kv_offload", action="store_true",
                        help="Keep the llama.cpp KV cache on GPU.")
    llm_kv.add_argument("--no-llm-kv-offload", dest="llm_kv_offload", action="store_false",
                        help="Keep the llama.cpp KV cache in system RAM to save VRAM.")
    parser.set_defaults(llm_kv_offload=None)
    low_vram = parser.add_mutually_exclusive_group()
    low_vram.add_argument("--low-vram", dest="low_vram_mode", action="store_true",
                          help="Unload the LLM after each enhance so ComfyUI can use the GPU (disables enhance∥render overlap).")
    low_vram.add_argument("--no-low-vram", dest="low_vram_mode", action="store_false",
                          help="Keep the LLM resident between enhance and ComfyUI renders.")
    parser.set_defaults(low_vram_mode=None)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--action", choices=("start", "stop", "restart", "cancel"),
                         help="Perform an action directly from the terminal, without opening the browser.")
    for action in ("start", "stop", "restart", "cancel"):
        actions.add_argument("--" + action, "-" + action.capitalize(), dest="action", action="store_const", const=action,
                             help="Cancel the pending action without interrupting running work." if action == "cancel" else
                             f"{action.capitalize()} services directly; Stop/Restart wait for active work.")
    parser.add_argument("--target", choices=(*NAMES, "selected"), default="selected", help="One service, or the selected mode's group.")
    args = parser.parse_args()
    if args.headless:
        args.mode = "render"
        args.render_host = args.render_host or "0.0.0.0"
        args.no_browser = True
    if (args.daemon or args.headless) and args.action:
        raise UserError("--daemon/--headless cannot be combined with a terminal action.")
    if args.headless and args.daemon:
        raise UserError("Choose --headless or --daemon, not both.")
    if args.daemon:
        pid = detach_launcher(sys.argv[1:])
        print(f"Imagine Studio launcher detached with PID {pid}. See {ROOT / 'engines' / 'launcher' / 'daemon.log'}.",
              flush=True)
        return
    if args.rendering_only:
        if args.mode is None:
            args.mode = "render"
        if args.render_host is None:
            args.render_host = "0.0.0.0"
    manager = Manager()
    manager.state_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=manager.state_dir / "controller.log", level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    config = dict(manager.config)
    for key in ("mode", "render_host", "model", "llm_gpu_layers", "llm_kv_offload", "low_vram_mode"):
        if (value := getattr(args, key)) is not None:
            config[key] = value
    if args.llm_gpu_layers is None:
        env_layers = os.environ.get("IMAGINE_LLM_GPU_LAYERS")
        if env_layers is not None:
            try:
                config["llm_gpu_layers"] = int(env_layers)
            except ValueError:
                raise UserError("IMAGINE_LLM_GPU_LAYERS must be a whole number.") from None
    if args.llm_kv_offload is None:
        env_kv = os.environ.get("IMAGINE_LLM_KV_OFFLOAD")
        if env_kv is not None:
            config["llm_kv_offload"] = env_kv.lower() in ("1", "true", "yes", "on")
    if args.low_vram_mode is None:
        env_low = os.environ.get("IMAGINE_LOW_VRAM")
        if env_low is not None:
            config["low_vram_mode"] = env_low.lower() in ("1", "true", "yes", "on")
    if args.listen_all:
        config["ui_host"] = "0.0.0.0"
    config = valid_config(config)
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
            if args.action not in ("stop", "cancel") and config != manager.config:
                controller_request(url, "/api/config", config)
            if args.action:
                if args.action == "cancel":
                    controller_request(url, "/api/cancel", {})
                    print("Pending action cancellation requested.", flush=True)
                else:
                    controller_request(url, "/api/action", {"action": args.action, "target": args.target, "mode": args.mode})
                    wait_for_action(lambda: controller_request(url, "/api/status")["operation"],
                                    lambda: controller_request(url, "/api/cancel", {}))
                return
            print(f"Imagine Studio control panel: {url}", flush=True)
            for remote_url in controller_request(url, "/api/status")["panel_urls"][1:]:
                print(f"Network control panel: {remote_url}", flush=True)
            if not args.no_browser:
                webbrowser.open(url)
            return
        if args.action not in ("stop", "cancel") and config != manager.config:
            manager.save_config(config)
        if args.action:
            if args.action == "cancel":
                raise UserError("No controller is running with a pending action to cancel.")
            manager.action(args.action, args.target, args.mode)
            wait_for_action(lambda: dict(manager.operation), manager.cancel.set)
            if manager.thread:
                manager.thread.join()
            return
        server = ControlServer(manager)
        url = server.origin + "/#" + server.token
        write_json(manager.state_dir / "control.json", {"identity": identity(os.getpid()), "url": url})
        print(f"Imagine Studio control panel: {url}", flush=True)
        for remote_url in server.urls(manager.status()["addresses"])[1:]:
            print(f"Network control panel: {remote_url}", flush=True)
        print("Closing this controller leaves managed services running. Reopen the launcher to manage them.", flush=True)
        if args.headless:
            manager.action("start", "selected", "render")
        if not args.no_browser and not args.headless:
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
    except (OSError, ValueError, UserError, http.client.HTTPException) as error:
        print(f"Launcher: {error}", file=sys.stderr)
        sys.exit(1)
