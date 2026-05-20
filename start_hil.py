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
from datetime import datetime

# Default Configuration
DEFAULT_PORT = "/dev/cu.usbserial-1120"
DEFAULT_LOG_DIR = "logs"
processes = []
log_files = []


def get_timestamp() -> str:
    """Return a compact timestamp string for log file naming."""
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def ensure_log_dir(log_dir: str) -> None:
    """Create log directory if it doesn't exist."""
    try:
        os.makedirs(log_dir, exist_ok=True)
    except OSError as e:
        print(f"\033[93m[WARN] Cannot create log dir '{log_dir}': {e}\033[0m")


def open_log_file(log_dir: str, service_name: str) -> object:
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


def get_commands(port, use_orbital=False, use_viewer3d=False):
    commands = [
        {
            "name": "BROKER",
            "cmd": [sys.executable, "-m", "ground-station.microservices.launcher", "--broker"],
            "wait": 2
        },
        {
            "name": "SERVER",
            "cmd": [sys.executable, "ground-station/hil/cubesat-hil/telemetrium_server.py"],
            "wait": 2
        },
        {
            "name": "BRIDGE",
            "cmd": [sys.executable, "ground-station/microservices/telemetry_bridge.py"],
            "wait": 1
        },
    ]
    
    # Add orbital propagator for GPS fallback
    if use_orbital:
        commands.append({
            "name": "ORBITAL",
            "cmd": [sys.executable, "-m", "ground-station.microservices.launcher", "--orbital"],
            "wait": 2
        })
    
    # Add 3D visualizer
    if use_viewer3d:
        commands.append({
            "name": "VIEWER3D",
            "cmd": [sys.executable, "-m", "ground-station.microservices.launcher", "--viewer3d"],
            "wait": 3
        })
    
    # HIL always last (publishes telemetry to broker that viewer3d consumes)
    commands.append({
        "name": "HIL",
        "cmd": [sys.executable, "ground-station/simulation/cubesat-sim/realtime_hil.py", "--gs", "--port", port, "--publish"],
        "wait": 1
    })
    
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


def main():
    parser = argparse.ArgumentParser(description="Launch CubeSat HIL Environment")
    parser.add_argument("--port", default=DEFAULT_PORT, help=f"Serial port for HIL (default: {DEFAULT_PORT})")
    parser.add_argument("--orbital", action="store_true", help="Start orbital propagator for GPS fallback")
    parser.add_argument("--viewer3d", action="store_true", help="Start 3D visualizer (PyVista)")
    parser.add_argument("--log-dir", default=DEFAULT_LOG_DIR,
                        help=f"Directory for per-service log files (default: {DEFAULT_LOG_DIR})")
    args = parser.parse_args()

    log_dir = args.log_dir
    ensure_log_dir(log_dir)

    print("\033[94m" + "="*50)
    print("🚀 Starting CubeSat HIL Environment")
    print(f"   📁 Logs: {os.path.abspath(log_dir)}")
    if args.orbital:
        print("   🛰️ GPS Fallback: Orbital Propagator ACTIVE")
    if args.viewer3d:
        print("   🌐 Viewer3D: ACTIVE (subscribe to broker)")
    print("="*50 + "\033[0m")
    
    commands = get_commands(args.port, use_orbital=args.orbital, use_viewer3d=args.viewer3d)
    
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
            
    print("\n\033[92m" + "="*50)
    print("✅ Environment is UP and RUNNING!")
    print("Dashboard: http://localhost:5000")
    if args.viewer3d:
        print("Viewer3D: http://localhost:8050")
    print("Press Ctrl+C to stop all services.")
    print("="*50 + "\033[0m\n")
    
    # Keep the script alive and check if processes are still running
    while True:
        time.sleep(1)
        for p in processes:
            if p.poll() is not None:
                print(f"\033[91m[WARNING] A service has stopped unexpectedly. Terminating others...\033[0m")
                signal_handler(None, None)

if __name__ == "__main__":
    main()
