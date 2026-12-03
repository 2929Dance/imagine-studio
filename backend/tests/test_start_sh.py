import os
import signal
import socket
import subprocess
import tempfile
import time
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(os.name == "posix" and Path("/proc").exists(), "requires Linux")
class LauncherTest(unittest.TestCase):
    def setUp(self):
        import pty

        self.pty = pty
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "scripts").mkdir()
        (self.root / "scripts" / "node-env.sh").write_text("ensure_node() { return 0; }\n")
        self.sockets = []
        self.ports = []
        for _ in range(4):
            sock = socket.socket()
            sock.bind(("127.0.0.1", 0))
            self.sockets.append(sock)
            self.ports.append(sock.getsockname()[1])
        service = self.root / "service.py"
        service.write_text(
            "import os, socket, subprocess, sys\n"
            "child = subprocess.Popen(['sleep', '300'])\n"
            "open(sys.argv[2], 'w').write(str(child.pid))\n"
            "sock = socket.socket()\n"
            "sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)\n"
            "sock.bind(('127.0.0.1', int(sys.argv[1])))\n"
            "sock.listen()\n"
            "while True:\n"
            "    connection, _ = sock.accept()\n"
            "    connection.close()\n"
        )
        entries = [
            f'  "{name}|{port}|{self.root}|python3 {service} {port} {self.root / (name + ".child")}"'
            for name, port in zip(("llama", "comfy", "backend", "frontend"), self.ports)
        ]
        original = (ROOT / "scripts" / "start.sh").read_text(encoding="utf8")
        start = original.index("SERVICES=(\n")
        end = original.index("\n)\n", start) + len("\n)")
        (self.root / "scripts" / "start.sh").write_text(original[:start] + "SERVICES=(\n" + "\n".join(entries) + "\n)" + original[end:])
        self.launcher = self.root / "scripts" / "start.sh"
        self.groups = []

    def tearDown(self):
        for pid in self.groups:
            try:
                os.killpg(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        for sock in self.sockets:
            sock.close()
        self.tmp.cleanup()

    def wait_for(self, condition):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if condition():
                return
            time.sleep(0.05)
        self.fail("timed out waiting for launcher")

    @staticmethod
    def alive(pid):
        try:
            state = Path(f"/proc/{pid}/stat").read_text().split(") ", 1)[1][0]
            return state != "Z"
        except FileNotFoundError:
            return False

    def started(self, names):
        files = [self.root / "engines" / "pids" / f"{name}.pid" for name in names]
        children = [self.root / f"{name}.child" for name in names]
        self.wait_for(lambda: all(p.exists() and p.read_text().strip() for p in files + children))
        self.groups = [int(p.read_text()) for p in files]
        child_pids = [int(p.read_text()) for p in children]
        self.assertTrue(all(os.getpgid(p) == p for p in self.groups))
        self.assertEqual([os.getpgid(p) for p in child_pids], self.groups)
        return files, child_pids

    def test_ctrl_c_stops_started_process_groups_only(self):
        self.sockets[0].listen()
        for sock in self.sockets[1:]:
            sock.close()
        pid, master = self.pty.fork()
        if pid == 0:
            os.execlp("bash", "bash", str(self.launcher))
        try:
            files, child_pids = self.started(("comfy", "backend", "frontend"))
            os.write(master, b"\x03")
            self.wait_for(lambda: not any(self.alive(p) for p in self.groups + child_pids))
            _, status = os.waitpid(pid, 0)
            pid = None
            self.assertEqual(os.waitstatus_to_exitcode(status), 0)
            self.assertTrue(all(not p.exists() for p in files))
            self.assertEqual(self.sockets[0].getsockname()[1], self.ports[0])
            with socket.create_connection(("127.0.0.1", self.ports[0]), timeout=1):
                pass
        finally:
            if pid is not None:
                try:
                    os.kill(pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
            os.close(master)

    def test_daemon_can_be_stopped_with_process_children(self):
        for sock in self.sockets:
            sock.close()
        subprocess.run(["bash", str(self.launcher), "--daemon"], check=True, capture_output=True, timeout=10)
        files, child_pids = self.started(("llama", "comfy", "backend", "frontend"))
        subprocess.run(["bash", str(self.launcher), "--stop"], check=True, capture_output=True, timeout=10)
        self.wait_for(lambda: not any(self.alive(p) for p in self.groups + child_pids))
        self.assertTrue(all(not p.exists() for p in files))

    def test_modes_start_and_stop_only_selected_services(self):
        for sock in self.sockets:
            sock.close()
        for mode, names in (("render", ("llama", "comfy")), ("web", ("backend", "frontend"))):
            with self.subTest(mode=mode):
                (self.root / "scripts" / "node-env.sh").write_text(
                    "ensure_node() { return 1; }\n" if mode == "render" else "ensure_node() { return 0; }\n"
                )
                subprocess.run(["bash", str(self.launcher), "--mode", mode, "--daemon"],
                               check=True, capture_output=True, timeout=10)
                files, child_pids = self.started(names)
                other = {"llama", "comfy", "backend", "frontend"} - set(names)
                self.assertTrue(all(not (self.root / "engines" / "pids" / f"{name}.pid").exists() for name in other))
                opposite = "web" if mode == "render" else "render"
                subprocess.run(["bash", str(self.launcher), "--mode", opposite, "--stop"],
                               check=True, capture_output=True, timeout=10)
                self.assertTrue(all(self.alive(pid) for pid in self.groups + child_pids))
                subprocess.run(["bash", str(self.launcher), "--mode", mode, "--stop"],
                               check=True, capture_output=True, timeout=10)
                self.wait_for(lambda: not any(self.alive(pid) for pid in self.groups + child_pids))
                self.assertTrue(all(not path.exists() for path in files))

    def test_invalid_mode_is_rejected(self):
        result = subprocess.run(["bash", str(self.launcher), "--mode", "invalid"],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 2)
        self.assertIn("unknown mode", result.stderr)


if __name__ == "__main__":
    unittest.main()
