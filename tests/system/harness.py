"""Simulated full-system testbench harness.

Starts the real services as subprocesses on ephemeral ports, waits for
readiness with wait-for helpers (no fixed sleeps), exposes broker and HTTP
clients, and guarantees teardown with per-service logs written outside the
repository.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import IO, Any, Callable, Iterable, Optional

import requests

REPO_ROOT = Path(__file__).resolve().parents[2]
PYTHON = sys.executable

TELEMETRIUM_SERVER = REPO_ROOT / "ground-station/hil/cubesat-hil/telemetrium_server.py"
TELEMETRY_BRIDGE = REPO_ROOT / "ground-station/microservices/telemetry_bridge.py"
REALTIME_HIL = REPO_ROOT / "ground-station/simulation/cubesat-sim/realtime_hil.py"
LAUNCHER_MODULE = "ground-station.microservices.launcher"

DEFAULT_TIMEOUT = 20.0


class StackStartupError(AssertionError):
    """Raised when a service or readiness condition does not come up in time."""


def free_port(exclude: Iterable[int] = ()) -> int:
    """Return a currently free localhost TCP port."""
    excluded = set(exclude)
    while True:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        finally:
            sock.close()
        if port not in excluded:
            return port


def port_open(host: str, port: int, timeout: float = 0.25) -> bool:
    """Return True when a TCP connection can be established."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def wait_until(
    predicate: Callable[[], Any],
    timeout: float = DEFAULT_TIMEOUT,
    interval: float = 0.1,
    description: str = "condition",
) -> Any:
    """Poll ``predicate`` until it returns a truthy value or the timeout expires."""
    deadline = time.monotonic() + timeout
    last_error: Optional[BaseException] = None
    while time.monotonic() < deadline:
        try:
            result = predicate()
            if result:
                return result
        except Exception as exc:  # noqa: BLE001 - surfaced in the timeout message
            last_error = exc
        time.sleep(interval)
    message = f"Timed out after {timeout:.1f}s waiting for {description}"
    if last_error is not None:
        message += f" (last error: {last_error!r})"
    raise StackStartupError(message)


class BrokerClient:
    """Minimal client for the newline-delimited JSON broker protocol."""

    def __init__(self, host: str = "127.0.0.1", port: int = 5555):
        self.host = host
        self.port = port
        self._sock: Optional[socket.socket] = None
        self._messages: list[dict] = []
        self._lock = threading.Lock()
        self._reader: Optional[threading.Thread] = None
        self._running = False

    def connect(self, timeout: float = 5.0) -> "BrokerClient":
        self._sock = socket.create_connection((self.host, self.port), timeout=timeout)
        self._sock.settimeout(0.2)
        self._running = True
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()
        return self

    def _send(self, payload: dict) -> None:
        assert self._sock is not None
        self._sock.sendall(json.dumps(payload).encode("utf-8") + b"\n")

    def register(self, component_type: str = "system_test") -> None:
        self._send({"type": "REGISTER", "component_type": component_type})

    def subscribe(self, topic: str) -> None:
        self._send({"type": "SUBSCRIBE", "topic": topic})

    def publish(self, topic: str, data: Any) -> None:
        self._send({"type": "PUBLISH", "topic": topic, "data": data})

    def _read_loop(self) -> None:
        buffer = b""
        while self._running:
            sock = self._sock
            if sock is None:
                break
            try:
                chunk = sock.recv(4096)
            except socket.timeout:
                continue
            except OSError:
                break
            if not chunk:
                break
            buffer += chunk
            while b"\n" in buffer:
                line, buffer = buffer.split(b"\n", 1)
                if not line.strip():
                    continue
                try:
                    message = json.loads(line.decode("utf-8"))
                except ValueError:
                    continue
                with self._lock:
                    self._messages.append(message)

    def messages(self, topic: Optional[str] = None) -> list[dict]:
        """Return collected messages, optionally filtered by topic."""
        with self._lock:
            items = list(self._messages)
        if topic is not None:
            items = [m for m in items if m.get("topic") == topic]
        return items

    def clear(self) -> None:
        with self._lock:
            self._messages.clear()

    def wait_for(
        self,
        topic: str,
        predicate: Callable[[dict], bool] = lambda m: True,
        timeout: float = DEFAULT_TIMEOUT,
        description: Optional[str] = None,
    ) -> dict:
        """Wait for a matching broker message published after this call."""
        since = len(self.messages(topic))

        def check() -> Optional[dict]:
            for message in self.messages(topic)[since:]:
                if predicate(message):
                    return message
            return None

        return wait_until(
            check,
            timeout=timeout,
            description=description or f"broker message on topic '{topic}'",
        )

    def close(self) -> None:
        self._running = False
        sock, self._sock = self._sock, None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass


class ManagedProcess:
    """A subprocess with captured logs and guaranteed termination."""

    def __init__(self, name: str, cmd: list[str], log_path: Path):
        self.name = name
        self.cmd = cmd
        self.log_path = log_path
        self.process: Optional[subprocess.Popen] = None
        self._log_file: Optional[IO[bytes]] = None

    def start(self) -> None:
        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"
        self._log_file = open(self.log_path, "wb")
        self.process = subprocess.Popen(
            self.cmd,
            cwd=str(REPO_ROOT),
            stdout=self._log_file,
            stderr=subprocess.STDOUT,
            env=env,
        )

    def is_alive(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def stop(self) -> None:
        process = self.process
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        if self._log_file is not None:
            try:
                self._log_file.close()
            except OSError:
                pass
            self._log_file = None

    def log_text(self) -> str:
        try:
            return self.log_path.read_text(errors="replace")
        except OSError:
            return ""


class SystemStack:
    """Real simulated stack: broker, OBC/orbital/GS sims, bridge, server, HIL."""

    def __init__(
        self,
        log_dir: Path,
        *,
        with_obc: bool = True,
        with_orbital: bool = True,
        with_gs: bool = True,
        with_bridge: bool = True,
        with_server: bool = True,
        with_hil: bool = True,
    ):
        self.log_dir = Path(log_dir)
        self.with_obc = with_obc
        self.with_orbital = with_orbital
        self.with_gs = with_gs
        self.with_bridge = with_bridge
        self.with_server = with_server
        self.with_hil = with_hil

        self.broker_host = "127.0.0.1"
        self.broker_port = free_port()
        self.http_port = free_port(exclude={self.broker_port})
        self.http_url = f"http://127.0.0.1:{self.http_port}"

        self._processes: list[ManagedProcess] = []
        self._clients: list[BrokerClient] = []
        self._started = False

    # ------------------------------------------------------------------ setup
    def start(self) -> "SystemStack":
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self._start_microservices()
        if self.with_server:
            self._start_server()
        if self.with_bridge:
            self._start_bridge()
        if self.with_hil:
            self._start_hil_mock()
        self._started = True
        return self

    def _start_process(self, name: str, cmd: list[str]) -> ManagedProcess:
        managed = ManagedProcess(name, cmd, self.log_dir / f"{name}.log")
        managed.start()
        self._processes.append(managed)
        return managed

    def _start_microservices(self) -> None:
        launcher_args = ["--broker", "--broker-port", str(self.broker_port)]
        launcher_args += ["--broker-host", self.broker_host]
        if self.with_obc:
            launcher_args.append("--obc")
        if self.with_orbital:
            launcher_args.append("--orbital")
        if self.with_gs:
            launcher_args.append("--gs")
        self._start_process("microservices", [PYTHON, "-m", LAUNCHER_MODULE, *launcher_args])
        self.wait_for("broker TCP port", lambda: port_open(self.broker_host, self.broker_port))

    def _start_server(self) -> None:
        self._start_process(
            "telemetrium_server",
            [
                PYTHON,
                str(TELEMETRIUM_SERVER),
                "--port",
                str(self.http_port),
                "--broker-host",
                self.broker_host,
                "--broker-port",
                str(self.broker_port),
            ],
        )
        self.wait_for(
            "telemetrium /api/health",
            lambda: self._health_ok(),
        )

    def _start_bridge(self) -> None:
        self._start_process(
            "telemetry_bridge",
            [
                PYTHON,
                str(TELEMETRY_BRIDGE),
                "--broker",
                self.broker_host,
                "--broker-port",
                str(self.broker_port),
                "--dashboard",
                self.http_url,
            ],
        )

    def _start_hil_mock(self) -> None:
        self._start_process(
            "realtime_hil",
            [
                PYTHON,
                str(REALTIME_HIL),
                "--mock",
                "--publish",
                "--broker-host",
                self.broker_host,
                "--broker-port",
                str(self.broker_port),
                "--no-log",
                "--startup-wait",
                "0",
            ],
        )

    def start_script(self, name: str, script: Path, args: list[str]) -> ManagedProcess:
        """Start an additional repository script inside the running stack."""
        return self._start_process(name, [PYTHON, str(script), *args])

    # ------------------------------------------------------------- readiness
    def _health_ok(self) -> bool:
        try:
            response = requests.get(f"{self.http_url}/api/health", timeout=1.0)
        except requests.RequestException:
            return False
        return response.status_code == 200

    def wait_for(
        self, description: str, predicate: Callable[[], Any], timeout: float = DEFAULT_TIMEOUT
    ):
        """Wait for a readiness condition, surfacing service logs on failure."""
        try:
            return wait_until(predicate, timeout=timeout, description=description)
        except StackStartupError as exc:
            raise StackStartupError(f"{exc}\n\n{self.log_summary()}") from None

    # ---------------------------------------------------------------- clients
    def broker_client(self) -> BrokerClient:
        client = BrokerClient(self.broker_host, self.broker_port).connect()
        self._clients.append(client)
        return client

    def get_json(self, path: str) -> Any:
        response = requests.get(f"{self.http_url}{path}", timeout=2.0)
        response.raise_for_status()
        return response.json()

    def post_json(self, path: str, payload: dict) -> requests.Response:
        return requests.post(f"{self.http_url}{path}", json=payload, timeout=2.0)

    # ----------------------------------------------------------------- health
    def assert_running(self) -> None:
        dead = [p.name for p in self._processes if not p.is_alive()]
        assert not dead, f"Services exited unexpectedly: {dead}\n\n{self.log_summary()}"

    def log_summary(self) -> str:
        sections = []
        for process in self._processes:
            log = process.log_text()
            tail = "\n".join(log.splitlines()[-40:])
            sections.append(
                f"--- {process.name} (exit={process.process.poll() if process.process else None}) ---\n{tail}"
            )
        return "\n".join(sections)

    # --------------------------------------------------------------- teardown
    def stop(self) -> None:
        for client in self._clients:
            client.close()
        self._clients.clear()
        for process in reversed(self._processes):
            process.stop()
        self._processes.clear()
        self._started = False

    def __enter__(self) -> "SystemStack":
        return self.start()

    def __exit__(self, exc_type, exc, tb) -> None:
        self.stop()
