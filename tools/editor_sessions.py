"""Owned timing editor processes: one per track, reserved independent ports."""
import os
import signal
import socket
import subprocess
import threading
import urllib.request


class EditorSessions:
    def __init__(self, root, python, first=8080, count=100):
        self.root, self.python, self.first, self.count = root, python, first, count
        self.script = os.path.join(root, "tools", "timing_server.py")
        self.rows = {}
        self.lock = threading.RLock()

    @staticmethod
    def identity(pid):
        try:
            with open(f"/proc/{pid}/stat") as f:
                fields = f.read().rsplit(")", 1)[1].split()
            return None if fields[0] == "Z" else fields[19]
        except (OSError, IndexError):
            return None

    def discover(self):
        # Also recover editors that survived a webapp restart, including the old 8080.
        for pid in os.listdir("/proc"):
            if not pid.isdigit():
                continue
            try:
                with open(f"/proc/{pid}/cmdline", "rb") as f:
                    args = f.read().decode().strip("\0").split("\0")
                i = args.index(self.script)
                base = args[i + 1]
                port = int(args[args.index("--port") + 1]) if "--port" in args else 8080
                ident = self.identity(int(pid))
                known = self.rows.get(port)
                if ident and (known is None or known["status"] == "closed" and known.get("identity") != ident):
                    self.rows[port] = dict(port=port, base=base, pid=int(pid), identity=ident,
                                           status="loading", proc=None, socket=None)
            except (OSError, ValueError, IndexError, UnicodeError):
                continue

    def alive(self, row):
        proc = row.get("proc")
        if proc is not None:
            return proc.poll() is None
        return row.get("pid") and self.identity(row["pid"]) == row.get("identity")

    def refresh(self):
        self.discover()
        for row in self.rows.values():
            if row["status"] in ("closed", "error") or row.get("socket"):
                continue
            if not self.alive(row):
                row["status"] = "closed"
                continue
            if row["status"] == "loading":
                try:
                    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                    with opener.open(urllib.request.Request(self.url(row), method="HEAD"), timeout=.25) as r:
                        if r.status == 200:
                            row["status"] = "ready"
                except Exception:
                    pass

    @staticmethod
    def url(row):
        return f'http://127.0.0.1:{row["port"]}/timing%20check.html'

    def view(self, row):
        return dict(slot=row["port"] - self.first + 1, port=row["port"], base=row["base"],
                    status=row["status"], url=self.url(row))

    def list(self):
        with self.lock:
            self.refresh()
            return [self.view(row) for _, row in sorted(self.rows.items())
                    if row["status"] not in ("closed",)]

    def existing(self, base):
        with self.lock:
            self.refresh()
            return next((r for r in self.rows.values() if r["base"] == base
                         and r["status"] in ("loading", "ready")), None)

    def reserve(self, base):
        with self.lock:
            existing = self.existing(base)
            if existing:
                return existing, False
            for port in range(self.first, self.first + self.count):
                if port in self.rows and self.rows[port]["status"] in ("loading", "ready"):
                    continue
                # In mirrored WSL a Windows listener may accept connections even when
                # Linux would allow bind. Never steal it or kill its process.
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=.05):
                        continue
                except OSError:
                    pass
                sock = socket.socket()
                try:
                    sock.bind(("0.0.0.0", port))
                except OSError:
                    sock.close()
                    continue
                row = dict(port=port, base=base, pid=None, identity=None, proc=None,
                           socket=sock, status="loading")
                self.rows[port] = row
                return row, True
            raise RuntimeError("Нет свободного порта редактора (8080–8179)")

    def launch(self, row, log_path):
        with self.lock:
            if row["status"] != "loading" or row.get("socket") is None:
                raise RuntimeError("Слот редактора уже закрыт")
            sock = row["socket"]
            try:
                with open(log_path, "w") as log:
                    proc = subprocess.Popen([self.python, "-u", self.script, row["base"],
                        "--host", "0.0.0.0", "--port", str(row["port"]),
                        "--socket-fd", str(sock.fileno())], cwd=self.root,
                        pass_fds=(sock.fileno(),), stdout=log, stderr=subprocess.STDOUT,
                        start_new_session=True)
                row.update(proc=proc, pid=proc.pid, identity=self.identity(proc.pid))
            finally:
                sock.close()
                row["socket"] = None

    def close(self, port):
        with self.lock:
            self.refresh()
            row = self.rows.get(port)
            if row is None:
                raise KeyError(port)
            if row.get("socket"):
                row["socket"].close()
                row["socket"] = None
            if self.alive(row):
                # Exact process identity, never fuser -k or a foreign Windows process.
                os.kill(row["pid"], signal.SIGTERM)
            row["status"] = "closed"
            return self.view(row)
