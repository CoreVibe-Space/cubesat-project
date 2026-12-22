#!/usr/bin/env python3
import sys

sys.path.insert(0, ".")

import math
import time

# Test all modules
print("=== Testing cubesat-hil ===\n")

# 1. Protocol
print("1. Testing protocol.py...")
from protocol import (
    TelemetryPacket,
    CommandBuilder,
    FlightMode,
    TelemetryData as ProtoTelemetryData,
)

pkt = TelemetryPacket(1000, (0.1, 0.2, 0.3), (0.01, 0.02, 0.03), 25.0, 0x03)
data = pkt.to_telemetry_data()
print(f"   TelemetryPacket created: mode={data.mode_name}, roll={data.euler_deg[0]:.1f}°")
print("   OK\n")

# 2. GPS Hybrid
print("2. Testing gps_hybrid.py...")
from gps_hybrid import GpsHybrid

gps = GpsHybrid(use_real=False)
pos = gps.get_position(60)
print(f"   GPS position: lat={pos.lat:.2f}, lon={pos.lon:.2f}")
print("   OK\n")

# 3. Terminal UI
print("3. Testing terminal_ui.py...")
from terminal_ui import TerminalUI, TelemetryData, GpsData

ui = TerminalUI()
demo_tlm = TelemetryData(
    battery_voltage=7.52,
    temperature=25.3,
    flight_mode="NOMINAL",
    energy_state="NOMINAL",
    quaternion_valid=True,
    euler_deg=[12.45, -5.23, 178.90],
    rates_deg_s=[0.05, -0.03, 0.12],
    quaternion=[0.923, 0.001, 0.384, 0.001],
    mag_field=[24.5, -12.3, 45.1],
    mtq_moment=[0.050, -0.020, 0.000],
    rw_speed=[0.000, 0.000, 0.000],
)
demo_gps = GpsData(latitude=-34.6, longitude=-58.4, altitude_km=450, valid=True)
ui.update(demo_tlm, demo_gps, "SIMULATION", 100.0)
ui.draw()
print("   OK\n")

# 4. PicoComm (without actual hardware)
print("4. Testing pico_comm.py...")
from pico_comm import PicoComm

comm = PicoComm()
ports = PicoComm.find_ports()
print(f"   Available ports: {ports}")
print("   OK\n")

# 5. Simulated telemetry generation
print("5. Testing simulated telemetry generation...")


def generate_sim_telemetry(sim_time):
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
        timestamp_ms, (roll_rad, pitch_rad, yaw_rad), (p_rate, q_rate, r_rate), temp, flags
    )


for i in range(3):
    pkt = generate_sim_telemetry(float(i))
    data = pkt.to_telemetry_data()
    print(f"   t={i}s: roll={data.euler_deg[0]:.1f}°, pitch={data.euler_deg[1]:.1f}°")
print("   OK\n")

print("=== All tests passed! ===")
ui.close()
