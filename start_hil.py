#!/usr/bin/env python3
"""
CubeSat HIL Environment Launcher
Automates the startup of all microservices in the correct order.
"""

import subprocess
import time
import sys
import os
import signal
import argparse
import socket
from datetime import datetime
from typing import IO, Optional, Tuple

# Default Configuration
DEFAULT_PORT = "/dev/cu.usbserial-1120"
DEFAULT_LOG_DIR = "logs"
DEFAULT_SERVER_PORT = 5000
DEFAULT_VIEWER3D_PORT = 8050
processes: list[subprocess.Popen] = []
log_files: list[IO[str]] = []


def get_timestamp() -> str:
    """Return a compact timestamp string for log file naming."""
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def ensure_log_dir(log_dir: str) -> None:
    """Create log directory if it doesn't exist."""
    try:
        os.makedirs(log_dir, exist_ok=True)
    except OSError as e:
        print(f"\033[93m[WARN] Cannot create log dir '{log_dir}': {e}\033[0m")


def open_log_file(log_dir: str, service_name: str) -> Tuple[Optional[IO[str]], Optional[str]]:
    """Open a log file for the given service. Returns file handle or None."""
    timestamp = get_timestamp()
    log_path = os.path.join(log_dir, f"{service_name}_{timestamp}.log")
    try:
        fh = open(log_path, "w")
        log_files.append(fh)
        return fh, log_path
    except OSError as e:
        print(f"\033[93m[WARN] Cannot open log for {service_name}: {e}\033[0m")
        return None, None


def get_commands(
    port,
    use_orbital=False,
    use_viewer3d=False,
    use_viewer3d_port=DEFAULT_VIEWER3D_PORT,
    use_hil_mock=False,
    use_server_port=DEFAULT_SERVER_PORT,
    sl1_keystore=None,
    sl1_state=None,
    sl1_direct=False,
):
    commands = [
        {
            "name": "BROKER",
            "cmd": [sys.executable, "-m", "ground-station.microservices.launcher", "--broker"],
            "wait": 2,
        },
        {
            "name": "SERVER",
            "cmd": [
                sys.executable,
                "ground-station/hil/cubesat-hil/telemetrium_server.py",
                "--port",
                str(use_server_port),
            ],
            "wait": 2,
        },
        {
            "name": "BRIDGE",
            "cmd": [
                sys.executable,
                "ground-station/microservices/telemetry_bridge.py",
                "--dashboard",
                f"http://localhost:{use_server_port}",
            ],
            "wait": 1,
        },
    ]

    # Add orbital propagator for GPS fallback
    if use_orbital:
        commands.append(
            {
                "name": "ORBITAL",
                "cmd": [sys.executable, "-m", "ground-station.microservices.launcher", "--orbital"],
                "wait": 2,
            }
        )

    # Add 3D visualizer
    if use_viewer3d:
        cmd = [sys.executable, "-m", "ground-station.microservices.launcher", "--viewer3d"]
        if use_viewer3d_port:
            cmd += ["--viewer3d-port", str(use_viewer3d_port)]
        commands.append({"name": "VIEWER3D", "cmd": cmd, "wait": 3})

    # HIL always last (publishes telemetry to broker that viewer3d consumes)
    if use_hil_mock:
        commands.append(
            {
                "name": "HIL",
                "cmd": [
                    sys.executable,
                    "ground-station/simulation/cubesat-sim/realtime_hil.py",
                    "--mock",
                    "--publish",
                ],
                "wait": 1,
            }
        )
    else:
        hil_cmd = [
            sys.executable,
            "ground-station/simulation/cubesat-sim/realtime_hil.py",
            "--gs",
            "--port",
            port,
            "--publish",
        ]
        if sl1_keystore and sl1_state:
            hil_cmd += ["--sl1-keystore", sl1_keystore, "--sl1-state", sl1_state]
            if sl1_direct:
                hil_cmd.append("--sl1-direct")
        commands.append(
            {
                "name": "HIL",
                "cmd": hil_cmd,
                "wait": 1,
            }
        )

    return commands


def signal_handler(sig, frame):
    print("\n\033[93m[STARTUP] Shutting down all services...\033[0m")
    for p in processes:
        try:
            p.terminate()
            p.wait(timeout=2)
        except:
            p.kill()
    for fh in log_files:
        try:
            fh.close()
        except OSError:
            pass
    print("\033[92m[STARTUP] All services stopped. Bye!\033[0m")
    sys.exit(0)


signal.signal(signal.SIGINT, signal_handler)


def is_port_free(host: str, port: int) -> bool:
    """Return True if the TCP port is available on the given host."""
    # Probe with connect first: a listener bound on 0.0.0.0 (e.g. macOS AirPlay
    # Receiver on port 5000) is not always detected by a bind probe on 127.0.0.1
    # when SO_REUSEADDR is set.
    probe_host = "127.0.0.1" if host in ("0.0.0.0", "") else host
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.2)
        if probe.connect_ex((probe_host, port)) == 0:
            return False
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind((host, port))
            return True
        except OSError:
            return False


def find_free_port(preferred_port: int, host: str = "127.0.0.1", max_tries: int = 20) -> int:
    """Find a free TCP port starting at the preferred port."""
    port = preferred_port
    for _ in range(max_tries):
        if is_port_free(host, port):
            return port
        port += 1
    return preferred_port


def acquire_single_instance_lock():
    """Prevent two start_hil.py stacks from sharing the broker/serial port."""
    try:
        import fcntl
    except ImportError:  # pragma: no cover - non-POSIX platform
        return None
    import tempfile

    lock_path = os.path.join(tempfile.gettempdir(), "cubesat_project_start_hil.lock")
    handle = open(lock_path, "w")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        print(
            "\033[91m[ERROR] Another start_hil.py instance is already running. "
            "Stop it before starting a second stack.\033[0m"
        )
        sys.exit(1)
    return handle


def main():
    _lock_handle = acquire_single_instance_lock()
    parser = argparse.ArgumentParser(description="Launch CubeSat HIL Environment")
    parser.add_argument(
        "--port", default=DEFAULT_PORT, help=f"Serial port for HIL (default: {DEFAULT_PORT})"
    )
    parser.add_argument(
        "--orbital", action="store_true", help="Start orbital propagator for GPS fallback"
    )
    parser.add_argument("--viewer3d", action="store_true", help="Start 3D visualizer (PyVista)")
    parser.add_argument(
        "--viewer3d-port",
        type=int,
        default=DEFAULT_VIEWER3D_PORT,
        help=f"Port for the 3D viewer (default: {DEFAULT_VIEWER3D_PORT})",
    )
    parser.add_argument(
        "--server-port",
        type=int,
        default=DEFAULT_SERVER_PORT,
        help=f"Port for the telemetry dashboard server (default: {DEFAULT_SERVER_PORT}; next free port is used if busy)",
    )
    parser.add_argument(
        "--hil-mock",
        action="store_true",
        help="Start realtime_hil in mock mode (no serial required)",
    )
    parser.add_argument(
        "--log-dir",
        default=DEFAULT_LOG_DIR,
        help=f"Directory for per-service log files (default: {DEFAULT_LOG_DIR})",
    )
    parser.add_argument(
        "--sl1-keystore",
        default=None,
        help="SL1 local keystore path (outside git); enables Secure Link v1 with --sl1-state",
    )
    parser.add_argument(
        "--sl1-state",
        default=None,
        help="SL1 persistent state path (outside git); required with --sl1-keystore",
    )
    parser.add_argument(
        "--sl1-direct",
        action="store_true",
        help="Serial port is a direct HC-12 adapter (do not send ARDUINO BRIDGE command)",
    )
    args = parser.parse_args()
    if bool(args.sl1_keystore) != bool(args.sl1_state):
        parser.error("--sl1-keystore and --sl1-state must be used together")

    log_dir = args.log_dir
    ensure_log_dir(log_dir)

    viewer3d_port = find_free_port(args.viewer3d_port) if args.viewer3d else args.viewer3d_port
    server_port = find_free_port(args.server_port)

    print("\033[94m" + "=" * 50)
    print("🚀 Starting CubeSat HIL Environment")
    commands = get_commands(
        args.port,
        use_orbital=args.orbital,
        use_viewer3d=args.viewer3d,
        use_viewer3d_port=viewer3d_port,
        use_hil_mock=args.hil_mock,
        use_server_port=server_port,
        sl1_keystore=args.sl1_keystore,
        sl1_state=args.sl1_state,
        sl1_direct=args.sl1_direct,
    )
    print(f"   📁 Logs: {os.path.abspath(log_dir)}")
    if server_port != args.server_port:
        print(f"   ⚠️  Port {args.server_port} is busy, dashboard using port {server_port}")
    if args.orbital:
        print("   🛰️ GPS Fallback: Orbital Propagator ACTIVE")
    if args.viewer3d:
        print(f"   🌐 Viewer3D: ACTIVE (subscribe to broker) on port {viewer3d_port}")
    if args.hil_mock:
        print("   🧪 HIL: MOCK mode (no serial port required)")
    elif args.sl1_keystore:
        mode = "direct HC-12" if args.sl1_direct else "Arduino BRIDGE"
        print(f"   🔐 HIL: Secure Link v1 (SL1) over {mode}")
    print("=" * 50 + "\033[0m")

    for entry in commands:
        name = entry["name"]
        cmd = entry["cmd"]
        wait = entry["wait"]

        log_fh, log_path = open_log_file(log_dir, name)
        log_indicator = f"→ {log_path}" if log_path else "[NO LOG]"

        print(f"[*] \033[1mStarting {name}...\033[0m  {log_indicator}")
        try:
            p = subprocess.Popen(cmd, stdout=log_fh, stderr=log_fh)
            processes.append(p)
        except Exception as e:
            print(f"\033[91m[ERROR] Failed to start {name}: {e}\033[0m")
            signal_handler(None, None)

        if wait > 0:
            time.sleep(wait)

    print("\n\033[92m" + "=" * 50)
    print("✅ Environment is UP and RUNNING!")
    print(f"Dashboard: http://localhost:{server_port}")
    if args.viewer3d:
        print(f"Viewer3D: http://localhost:{viewer3d_port}")
    print("Press Ctrl+C to stop all services.")
    print("=" * 50 + "\033[0m\n")

    # Keep the script alive and check if processes are still running
    while True:
        time.sleep(1)
        for p in processes:
            if p.poll() is not None:
                print(
                    f"\033[91m[WARNING] A service has stopped unexpectedly. Terminating others...\033[0m"
                )
                signal_handler(None, None)


if __name__ == "__main__":
    main()
