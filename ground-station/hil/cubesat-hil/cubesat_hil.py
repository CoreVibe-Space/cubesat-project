#!/usr/bin/env python3
"""
CubeSat HIL Terminal
Hardware-in-the-Loop interface for cubesat-obc on Raspberry Pi Pico 2W
"""

import argparse
import logging
import signal
import sys
import time
from datetime import datetime
from typing import Optional

from pico_comm import PicoComm
from protocol import CommandBuilder, FlightMode, TelemetryPacket
from terminal_ui import TerminalUI, TelemetryData, GpsData
from gps_hybrid import GpsHybrid

try:
    from visualizer import CubeSatVisualizer

    VISUALIZER_AVAILABLE = True
except ImportError:
    VISUALIZER_AVAILABLE = False

VISUALIZER_NOT_SUPPORTED = False

import threading

CONNECTION_PICO_CONNECTED = "PICO_CONNECTED"
CONNECTION_PICO_NO_GPS = "PICO_NO_GPS"
CONNECTION_SIMULATION = "SIMULATION"


def setup_logging(enable_log: bool, log_filename: Optional[str] = None):
    """Configure logging based on arguments."""
    if log_filename is None:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        log_filename = f"cubesat_hil_{timestamp}.log"

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        handlers=[logging.FileHandler(log_filename), logging.StreamHandler(sys.stdout)],
    )
    return logging.getLogger(__name__)


class SimulatedOrbit:
    """Generate simulated orbital position."""

    def __init__(
        self,
        altitude_km: float = 400.0,
        inclination_deg: float = 97.0,
        initial_lat: float = -34.6,
        initial_lon: float = -58.4,
    ):
        import math

        self.altitude_km = altitude_km
        self.inclination_deg = inclination_deg
        self.initial_lat = initial_lat
        self.initial_lon = initial_lon

        earth_radius_km = 6371.0
        orbital_radius_km = earth_radius_km + altitude_km
        inclination_rad = math.radians(inclination_deg)

        self.orbital_period_sec = 2 * math.pi * math.sqrt((orbital_radius_km**3) / 398600.4)

        self.earth_rotation_rate = 360.0 / 86164.0
        self._start_time = time.time()

    def get_position(self, sim_time: float) -> tuple[float, float, float]:
        import math

        mean_anomaly = (2 * math.pi * sim_time) / self.orbital_period_sec

        raan = math.radians(self.initial_lon + self.earth_rotation_rate * sim_time)

        argument_of_latitude = mean_anomaly

        inclination_rad = math.radians(self.inclination_deg)

        lat_sin = math.sin(inclination_rad) * math.sin(argument_of_latitude)
        lat_sin = max(-1.0, min(1.0, lat_sin))  # Clamp to [-1, 1]
        lat = math.degrees(math.asin(lat_sin))

        lon = math.degrees(raan + argument_of_latitude * math.cos(inclination_rad))

        return lat, lon, self.altitude_km


def generate_simulated_telemetry(sim_time: float, orbit: SimulatedOrbit) -> TelemetryPacket:
    """Generate simulated telemetry data for testing."""
    import math

    timestamp_ms = int(sim_time * 1000)

    roll = 15.0 * math.sin(0.1 * sim_time)
    pitch = 10.0 * math.sin(0.15 * sim_time + 0.5)
    yaw = (180.0 + 0.05 * sim_time) % 360.0 - 180.0

    roll_rad = math.radians(roll)
    pitch_rad = math.radians(pitch)
    yaw_rad = math.radians(yaw)

    p_rate = 0.5 * math.sin(0.2 * sim_time)
    q_rate = 0.3 * math.sin(0.25 * sim_time + 0.3)
    r_rate = 0.2 * math.sin(0.15 * sim_time + 0.6)

    temp = 25.0 + 5.0 * math.sin(0.05 * sim_time)

    flags = 0x03

    return TelemetryPacket(
        timestamp_ms=timestamp_ms,
        attitude=(roll_rad, pitch_rad, yaw_rad),
        rates=(p_rate, q_rate, r_rate),
        temp=temp,
        flags=flags,
    )


def packet_to_ui_telemetry(packet: TelemetryPacket) -> TelemetryData:
    """Convert protocol TelemetryPacket to terminal_ui TelemetryData."""
    import math
    from protocol import parse_flags

    flags_data = parse_flags(packet.flags)

    euler_deg = (
        math.degrees(packet.attitude[0]),
        math.degrees(packet.attitude[1]),
        math.degrees(packet.attitude[2]),
    )

    rates_deg_s = (
        math.degrees(packet.rates[0]),
        math.degrees(packet.rates[1]),
        math.degrees(packet.rates[2]),
    )

    # Convert attitude from radians (simulation) to degrees (consistent with HC12 protocol)
    roll = math.degrees(packet.attitude[0])
    pitch = math.degrees(packet.attitude[1])
    yaw = math.degrees(packet.attitude[2])

    cy = math.cos(yaw * 0.5)
    sy = math.sin(yaw * 0.5)
    cp = math.cos(pitch * 0.5)
    sp = math.sin(pitch * 0.5)
    cr = math.cos(roll * 0.5)
    sr = math.sin(roll * 0.5)

    w = cr * cp * cy + sr * sp * sy
    x = sr * cp * cy - cr * sp * sy
    y = cr * sp * cy + sr * cp * sy
    z = cr * cp * sy - sr * sp * cy

    return TelemetryData(
        battery_voltage=7.4,
        temperature=packet.temp,
        flight_mode="NOMINAL",
        energy_state=flags_data["energy_state"].name,
        quaternion_valid=flags_data["imu_valid"],
        euler_deg=list(euler_deg),
        rates_deg_s=list(rates_deg_s),
        quaternion=[w, x, y, z],
        mag_field=[24.5, -12.3, 45.1],
        mtq_moment=[0.050, -0.020, 0.000],
        rw_speed=[0.000, 0.000, 0.000],
    )


def main():
    parser = argparse.ArgumentParser(description="CubeSat HIL Terminal")
    parser.add_argument(
        "--port", type=str, default=None, help="Serial port for Pico (auto-detect if not specified)"
    )
    parser.add_argument("--sim", action="store_true", help="Run in simulation mode (no Pico)")
    parser.add_argument("--viz", action="store_true", help="Enable 3D visualizer")
    parser.add_argument("--log", action="store_true", help="Enable logging to file")
    parser.add_argument("--no-gps", action="store_true", help="Force simulated GPS")
    parser.add_argument(
        "--time-accel",
        type=float,
        default=600.0,
        help="Time acceleration factor for simulation (default: 600x)",
    )
    args = parser.parse_args()

    logger = setup_logging(args.log)

    if args.viz and not VISUALIZER_AVAILABLE:
        logger.warning("Visualizer requested but PyVista not available")

    logger.info("Starting CubeSat HIL Terminal")
    logger.info(f"Simulation mode: {args.sim}")
    logger.info(f"Visualizer: {args.viz}")
    logger.info(f"Logging: {args.log}")
    logger.info(f"Force simulated GPS: {args.no_gps}")
    logger.info(f"Time acceleration: {args.time_accel}x")

    pico_comm: Optional[PicoComm] = None
    if not args.sim:
        pico_comm = PicoComm(port=args.port)
        if not pico_comm.connect():
            logger.warning("Could not connect to Pico, falling back to simulation mode")
            args.sim = True

    terminal_ui = TerminalUI()
    terminal_ui.enable_input()

    use_real_gps = not args.no_gps and not args.sim
    gps_hybrid = GpsHybrid(use_real=use_real_gps)

    orbit = SimulatedOrbit()

    visualizer: Optional[CubeSatVisualizer] = None
    if args.viz and VISUALIZER_AVAILABLE:
        try:
            visualizer = CubeSatVisualizer()
            visualizer._open = True
            logger.info("Visualizer initialized")
        except Exception as e:
            logger.error(f"Failed to initialize visualizer: {e}")
            visualizer = None

    sim_time = 0.0
    time_accel = args.time_accel
    last_update = time.time()
    running = True
    current_mode = FlightMode.FM_NOMINAL

    def signal_handler(sig, frame):
        nonlocal running
        logger.info("Received interrupt signal, shutting down...")
        running = False

    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    connection_state = CONNECTION_SIMULATION if args.sim else CONNECTION_PICO_CONNECTED

    logger.info("Entering main loop...")

    try:
        while running:
            current_time = time.time()
            dt = current_time - last_update
            last_update = current_time
            sim_time += dt

            if args.sim:
                packet = generate_simulated_telemetry(sim_time * time_accel, orbit)
                telemetry_data = packet_to_ui_telemetry(packet)
                telemetry_data.flight_mode = "NOMINAL"
                connection_state = CONNECTION_SIMULATION
            else:
                packet = pico_comm.get_packet(timeout=0.1)
                if packet is None:
                    if not pico_comm.is_connected:
                        connection_state = CONNECTION_PICO_NO_GPS
                    time.sleep(0.01)
                    continue
                protocol_telemetry = packet.to_telemetry_data()
                telemetry_data = packet_to_ui_telemetry(packet)
                telemetry_data.flight_mode = protocol_telemetry.mode_name
                connection_state = CONNECTION_PICO_CONNECTED

            gps_position = gps_hybrid.get_position(sim_time * time_accel)

            gps_data = GpsData(
                latitude=gps_position.lat,
                longitude=gps_position.lon,
                altitude_km=gps_position.alt_m / 1000.0,
                valid=gps_position.valid,
            )

            terminal_ui.update(telemetry_data, gps_data, connection_state, sim_time)
            terminal_ui.draw()

            if visualizer is not None:
                try:
                    visualizer.update(
                        position=(
                            gps_data.latitude,
                            gps_data.longitude,
                            gps_data.altitude_km * 1000,
                        ),
                        euler_deg=tuple(telemetry_data.euler_deg),
                        mtq_moment=tuple(telemetry_data.mtq_moment),
                        rw_speed=tuple(telemetry_data.rw_speed),
                    )
                except Exception as e:
                    logger.warning(f"Visualizer update error: {e}")

            command = terminal_ui.handle_input()
            if command:
                logger.info(f"Received command: {command}")

                if command == "Q":
                    terminal_ui.print_message("Quit requested")
                    break

                elif command == "1":
                    mode = FlightMode.FM_DETUMBLE
                    if pico_comm and not args.sim:
                        pico_comm.send_command(CommandBuilder.set_mode(mode))
                    current_mode = mode
                    telemetry_data.flight_mode = "DETUMBLE"
                    terminal_ui.print_message(f"Mode: DETUMBLE")

                elif command == "2":
                    mode = FlightMode.FM_SAFE
                    if pico_comm and not args.sim:
                        pico_comm.send_command(CommandBuilder.set_mode(mode))
                    current_mode = mode
                    telemetry_data.flight_mode = "SAFE"
                    terminal_ui.print_message(f"Mode: SAFE")

                elif command == "3":
                    mode = FlightMode.FM_NOMINAL
                    if pico_comm and not args.sim:
                        pico_comm.send_command(CommandBuilder.set_mode(mode))
                    current_mode = mode
                    telemetry_data.flight_mode = "NOMINAL"
                    terminal_ui.print_message(f"Mode: NOMINAL")

                elif command == "4":
                    mode = FlightMode.FM_DIAGNOSTIC
                    if pico_comm and not args.sim:
                        pico_comm.send_command(CommandBuilder.set_mode(mode))
                    current_mode = mode
                    telemetry_data.flight_mode = "DIAGNOSTIC"
                    terminal_ui.print_message(f"Mode: DIAGNOSTIC")

                elif command == "5":
                    mode = FlightMode.FM_PAYLOAD
                    if pico_comm and not args.sim:
                        pico_comm.send_command(CommandBuilder.set_mode(mode))
                    current_mode = mode
                    telemetry_data.flight_mode = "PAYLOAD"
                    terminal_ui.print_message(f"Mode: PAYLOAD")

                elif command == "6":
                    if pico_comm and not args.sim:
                        pico_comm.send_command(CommandBuilder.reboot())
                    terminal_ui.print_message("Reboot command sent")

                elif command == "V":
                    if visualizer is None:
                        terminal_ui.print_message("Use --viz flag at startup")
                    elif not visualizer._open:
                        terminal_ui.print_message("Viz not initialized")
                    else:
                        try:
                            import matplotlib.pyplot as plt

                            plt.pause(0.01)
                            terminal_ui.print_message("Visualizer rendered")
                        except Exception as e:
                            terminal_ui.print_message(f"Render error: {e}")

                elif command == "R":
                    if visualizer is not None:
                        if visualizer.is_recording:
                            visualizer.stop_recording()
                            terminal_ui.print_message("Recording stopped")
                        else:
                            filename = visualizer.start_recording()
                            terminal_ui.print_message(f"Recording: {filename}")

                elif command == "S":
                    if not args.sim:
                        args.sim = True
                        connection_state = CONNECTION_SIMULATION
                        if pico_comm:
                            pico_comm.disconnect()
                            pico_comm = None
                        terminal_ui.print_message("Switched to simulation mode")

                elif command == "L":
                    args.log = not args.log
                    terminal_ui.print_message(f"Logging: {'ON' if args.log else 'OFF'}")

            time.sleep(0.5)  # Update every 500ms for visible display

    except KeyboardInterrupt:
        logger.info("Keyboard interrupt received")

    finally:
        logger.info("Shutting down...")

        if pico_comm:
            pico_comm.disconnect()

        if visualizer:
            visualizer.close()

        terminal_ui.close()

        logger.info("Shutdown complete")


if __name__ == "__main__":
    main()
