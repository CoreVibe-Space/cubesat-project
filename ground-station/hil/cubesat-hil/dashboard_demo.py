#!/usr/bin/env python3
"""Dashboard Demo Server - Run dashboard with simulated telemetry.

Usage:
    python dashboard_demo.py [--port PORT]

This starts a simple Flask server that:
1. Serves the dashboard UI
2. Generates simulated telemetry data
3. Responds to /api/latest with mock data
"""

import argparse
import random
import math
import time
import threading
from flask import Flask, jsonify, send_from_directory, make_response
from pathlib import Path

# Dashboard directory
DASHBOARD_DIR = Path(__file__).parent / "dashboard"

app = Flask(__name__, static_folder=str(DASHBOARD_DIR / "static"))

# CORS headers for all responses
@app.after_request
def add_cors_headers(response):
    response.headers['Access-Control-Allow-Origin'] = '*'
    response.headers['Access-Control-Allow-Methods'] = 'GET, POST, PUT, DELETE, OPTIONS'
    response.headers['Access-Control-Allow-Headers'] = 'Content-Type'
    return response

# Handle OPTIONS for preflight
@app.route('/api/<path:path>', methods=['OPTIONS'])
def cors_options(path):
    return make_response('', 204)

# Simulated state
class SimState:
    def __init__(self):
        self.time_offset = 0
        self.mode = 0
        self.pitch = 0.0
        self.roll = 0.0
        self.yaw = 0.0
        self.temp = 25.0
        self.humidity = 45.0
        self.vbus = 5.0
        self.vbat = 3.85
        self.ibus = 150
        self.pbus = 750
        self.isol = 180
        self.sol_v = 6.5
        self.sol_p = 650
        self.energy = 0  # 0=NOMINAL, 1=LOW, 2=CRITICAL, 3=EMERGENCY
        self.lat = -34.6037
        self.lon = -58.3816
        self.alt = 400000
        self.sat_count = 8
        self.hdop = 1.2
        self.gps_fix = 2
        self.sun_x = 0.85
        self.sun_y = 0.72
        self.packets_received = 0
        self.packets_valid = 0

sim = SimState()
lock = threading.Lock()

def generate_telemetry():
    """Generate simulated telemetry values."""
    with lock:
        sim.time_offset += 1
        sim.packets_received += 1
        sim.packets_valid += 1
        
        # Slowly vary attitude
        sim.pitch += random.uniform(-0.5, 0.5)
        sim.roll += random.uniform(-0.3, 0.3)
        sim.yaw += random.uniform(-0.2, 0.2)
        sim.pitch = max(-15, min(15, sim.pitch))
        sim.roll = max(-20, min(20, sim.roll))
        sim.yaw = (sim.yaw + 360) % 360
        
        # Slowly vary temperature
        sim.temp += random.uniform(-0.3, 0.4)
        sim.temp = max(15, min(45, sim.temp))
        
        # Vary humidity
        sim.humidity += random.uniform(-1, 1.5)
        sim.humidity = max(30, min(70, sim.humidity))
        
        # Vary voltage
        sim.vbus = 5.0 + random.uniform(-0.05, 0.1)
        sim.vbat = max(3.0, min(4.2, sim.vbat - random.uniform(0, 0.002)))
        
        # Vary current
        sim.ibus = max(0, min(500, 150 + random.randint(-30, 50)))
        sim.isol = max(0, min(300, 180 + random.randint(-40, 60)))
        
        # Slow orbit movement
        sim.lat += random.uniform(-0.0001, 0.00015)
        sim.lon += random.uniform(-0.0001, 0.00012)
        sim.alt += random.uniform(-50, 30)
        
        # Sun sensor variation
        sim.sun_x = max(0, min(1, sim.sun_x + random.uniform(-0.05, 0.05)))
        sim.sun_y = max(0, min(1, sim.sun_y + random.uniform(-0.05, 0.05)))
        
        # Mode transitions (rare)
        if random.random() < 0.01:
            sim.mode = (sim.mode + 1) % 6  # 0-5: BOOT..PAYLOAD
        
        # Energy state from battery voltage (LiPo 1S thresholds)
        if sim.vbat >= 3.6:
            sim.energy = 0  # NOMINAL
        elif sim.vbat >= 3.3:
            sim.energy = 1  # LOW
        elif sim.vbat >= 3.0:
            sim.energy = 2  # CRITICAL
        else:
            sim.energy = 3  # EMERGENCY
        
        # Power bus = V * I
        sim.pbus = int(sim.vbus * sim.ibus)
        sim.sol_v = 6.5 + random.uniform(-0.3, 0.3)
        sim.sol_p = int(sim.sol_v * 1000 * sim.isol / 1000)  # mW
        
        base_time = 1700000000 + sim.time_offset
        
        # Build OBC-style flags byte (telemetry_task.c bit definitions):
        #   Bit 0: IMU_VALID, Bit 1: TEMP_VALID, Bit 2: HUMIDITY_VALID,
        #   Bit 3: LUX_VALID,  Bit 4: RTC_VALID, Bits 7:5: energy_state
        obc_flags = (sim.energy << 5) | 0x1F  # all sensors valid + energy
        
        return {
            "timestamp": base_time,
            "flight_mode": sim.mode,
            "mission_phase": sim.mode,
            "pitch": round(sim.pitch, 2),
            "roll": round(sim.roll, 2),
            "yaw": round(sim.yaw, 2),
            "attitude_pitch": round(sim.pitch, 2),
            "attitude_roll": round(sim.roll, 2),
            "attitude_yaw": round(sim.yaw, 2),
            "obc_temp": round(sim.temp, 1),
            "temperature": round(sim.temp, 1),
            "humidity": round(sim.humidity, 1),
            "vbus_voltage": round(sim.vbus, 2),
            "voltage": round(sim.vbus * 1000, 0),
            "vbat_voltage": round(sim.vbat, 2),
            "ibus_current": int(sim.ibus),
            "current": int(sim.ibus),
            "isol_current": int(sim.isol),
            "power_mw": sim.pbus,
            "pbus_mw": sim.pbus,
            "solar_voltage_mv": int(sim.sol_v * 1000),
            "solar_power_mw": sim.sol_p,
            "energy_state": sim.energy,
            "latitude": round(sim.lat, 6),
            "gps_lat": round(sim.lat, 6),
            "longitude": round(sim.lon, 6),
            "gps_lon": round(sim.lon, 6),
            "altitude": int(sim.alt),
            "gps_alt": int(sim.alt),
            "sat_count": sim.sat_count,
            "satellites": sim.sat_count,
            "hdop": round(sim.hdop, 1),
            "gps_fix": sim.gps_fix,
            "gps_valid": sim.gps_fix,
            "sun_x": round(sim.sun_x, 2),
            "sun_y": round(sim.sun_y, 2),
            "sx": round(sim.sun_x, 2),
            "sy": round(sim.sun_y, 2),
            "flags": obc_flags,
            "gps_source": "propagator",
            "gps_propagator_lat": round(sim.lat, 6),
            "gps_propagator_lon": round(sim.lon, 6),
            "gps_propagator_alt": int(sim.alt),
            "is_valid": True,
            "raw_packet": {"simulated": True},
        }

@app.route('/')
def index():
    return send_from_directory(DASHBOARD_DIR, 'index.html')

@app.route('/static/<path:filename>')
def static_files(filename):
    return send_from_directory(DASHBOARD_DIR / "static", filename)

@app.route('/api/latest')
def latest():
    return jsonify(generate_telemetry())

@app.route('/api/telemetry')
def telemetry():
    return jsonify([generate_telemetry()])

@app.route('/api/responses', methods=['GET', 'DELETE'])
def responses():
    return jsonify([])

@app.route('/api/command', methods=['POST'])
def command():
    return jsonify({"status": "success", "message": "Demo mode - command logged"})

@app.route('/api/health')
def health():
    return jsonify({"status": "healthy", "mode": "demo"})

@app.route('/api/metrics')
def metrics():
    with lock:
        return jsonify({
            "packets_received": sim.packets_received,
            "packets_stored": sim.packets_received,
            "parser_total": sim.packets_received,
            "parser_errors": 0,
            "parser_crc_errors": 0,
            "success_rate": 100.0,
        })

def main():
    parser = argparse.ArgumentParser(description='Run dashboard demo server')
    parser.add_argument('--port', type=int, default=5000, help='Port to listen on')
    parser.add_argument('--host', default='127.0.0.1', help='Host to bind to')
    args = parser.parse_args()
    
    print(f"🚀 Starting Dashboard Demo Server")
    print(f"   URL: http://{args.host}:{args.port}")
    print(f"   Dashboard: http://{args.host}:{args.port}/")
    print(f"   Mode: SIMULATED TELEMETRY")
    print("")
    print("Press Ctrl+C to stop")
    
    app.run(host=args.host, port=args.port, debug=False)

if __name__ == '__main__':
    main()