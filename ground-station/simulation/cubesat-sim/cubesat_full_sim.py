"""
CubeSat Full Mission Simulation
Complete lifecycle: Launch -> Boot -> Detumble -> Nominal
"""

import math
import numpy as np
from enum import Enum
from dataclasses import dataclass
from typing import Optional, Tuple


class CubeSatState(Enum):
    LAUNCH = "launch"
    BOOT = "boot"
    DETUMBLE = "detumble"
    NOMINAL = "nominal"
    SAFE = "safe"
    END_OF_LIFE = "end_of_life"


@dataclass
class OrbitalParams:
    semi_major_axis: float = 6778.0  # 400km altitude
    eccentricity: float = 0.001
    inclination: float = 51.6
    raan: float = 235.0  # Degrees
    argument_perigee: float = 0.0
    true_anomaly: float = 0.0
    
    def orbital_period(self) -> float:
        mu = 398600.4418  # km^3/s^2
        return 2 * math.pi * math.sqrt(self.semi_major_axis**3 / mu)
    
    def orbital_velocity(self) -> float:
        mu = 398600.4418
        return math.sqrt(mu * (2/self.semi_major_axis - 1/self.semi_major_axis))


@dataclass
class AttitudeState:
    roll: float = 0.0
    pitch: float = 0.0
    yaw: float = 0.0
    roll_rate: float = 0.0
    pitch_rate: float = 0.0
    yaw_rate: float = 0.0


class CubeSatSimulator:
    EARTH_RADIUS = 6371.0
    
    def __init__(self):
        self.state = CubeSatState.LAUNCH
        self.t = 0.0
        self.dt = 0.1
        
        self.orbital = OrbitalParams()
        self.attitude = AttitudeState()
        
        self._state_time = 0.0
        self._mission_elapsed_time = 0.0
        
        self._detumble_target_rate = 0.05  # deg/s
        self._detumble_duration = 60.0  # seconds
        
        self._boot_duration = 10.0
        
        self._telemetry = {}
        
    def reset(self):
        self.state = CubeSatState.LAUNCH
        self.t = 0.0
        self.orbital = OrbitalParams()
        self.attitude = AttitudeState()
        self._state_time = 0.0
        
    def update(self, dt: Optional[float] = None) -> dict:
        if dt is not None:
            self.dt = dt
        
        self.t += self.dt
        self._state_time += self.dt
        self._mission_elapsed_time += self.dt
        
        if self.state == CubeSatState.LAUNCH:
            self._update_launch()
        elif self.state == CubeSatState.BOOT:
            self._update_boot()
        elif self.state == CubeSatState.DETUMBLE:
            self._update_detumble()
        elif self.state == CubeSatState.NOMINAL:
            self._update_nominal()
            
        return self.get_telemetry()
    
    def _update_launch(self):
        """Launch phase: deployment from capsule"""
        if self._state_time < 2.0:
            self.orbital.semi_major_axis = 6500.0
            self.attitude.roll_rate = 5.0
            self.attitude.pitch_rate = -3.0
            self.attitude.yaw_rate = 2.0
        elif self._state_time < 5.0:
            drift_rate = (self._state_time - 2.0) / 3.0
            self.orbital.semi_major_axis = 6500.0 + drift_rate * 778.0
            self.attitude.roll_rate *= 0.98
            self.attitude.pitch_rate *= 0.98
            self.attitude.yaw_rate *= 0.98
        else:
            self._transition_to(CubeSatState.BOOT)
    
    def _update_boot(self):
        """Boot phase: startup sequence"""
        if self._state_time >= self._boot_duration:
            self._transition_to(CubeSatState.DETUMBLE)
    
    def _update_detumble(self):
        """Detumble phase: reduce angular velocity using B-dot"""
        if self._state_time >= self._detumble_duration:
            self._transition_to(CubeSatState.NOMINAL)
            return
        
        decay_rate = 0.95
        self.attitude.roll_rate *= decay_rate
        self.attitude.pitch_rate *= decay_rate
        self.attitude.yaw_rate *= decay_rate
        
        self.attitude.roll += self.attitude.roll_rate * self.dt
        self.attitude.pitch += self.attitude.pitch_rate * self.dt
        self.attitude.yaw += self.attitude.yaw_rate * self.dt
    
    def _update_nominal(self):
        """Nominal phase: orbit maintenance and correction"""
        mu = 398600.4418
        r = self.orbital.semi_major_axis
        v = math.sqrt(mu / r)
        
        self.orbital.true_anomaly += (v / r) * self.dt
        if self.orbital.true_anomaly > 2 * math.pi:
            self.orbital.true_anomaly -= 2 * math.pi
            
        rate_damping = 0.999
        self.attitude.roll_rate *= rate_damping
        self.attitude.pitch_rate *= rate_damping
        self.attitude.yaw_rate *= rate_damping
        
        self.attitude.roll += self.attitude.roll_rate * self.dt
        self.attitude.pitch += self.attitude.pitch_rate * self.dt
        self.attitude.yaw += self.attitude.yaw_rate * self.dt
    
    def _transition_to(self, new_state: CubeSatState):
        self.state = new_state
        self._state_time = 0.0
        print(f"[CUBESAT] Transition: {self.state.value.upper()}")
    
    def get_position_ecef(self) -> Tuple[float, float, float]:
        """Get position in ECEF coordinates"""
        r = self.orbital.semi_major_axis + self.EARTH_RADIUS
        
        inc_rad = math.radians(self.orbital.inclination)
        raan_rad = math.radians(self.orbital.raan)
        arg_p_rad = math.radians(self.orbital.argument_perigee)
        nu_rad = math.radians(self.orbital.true_anomaly)
        
        p = r * math.cos(nu_rad)
        q = r * math.sin(nu_rad)
        
        x_orb = p
        y_orb = q
        z_orb = 0
        
        x_inc = x_orb
        y_inc = y_orb * math.cos(inc_rad) - z_orb * math.sin(inc_rad)
        z_inc = y_orb * math.sin(inc_rad) + z_orb * math.cos(inc_rad)
        
        x_ecef = x_inc * math.cos(raan_rad) - y_inc * math.sin(raan_rad)
        y_ecef = x_inc * math.sin(raan_rad) + y_inc * math.cos(raan_rad)
        z_ecef = z_inc
        
        return (x_ecef, y_ecef, z_ecef)
    
    def get_lat_lon_alt(self) -> Tuple[float, float, float]:
        """Get geodetic coordinates"""
        x, y, z = self.get_position_ecef()
        
        r = math.sqrt(x**2 + y**2 + z**2)
        lat = math.asin(z / r)
        
        lon = math.atan2(y, x)
        alt = r - self.EARTH_RADIUS
        
        lat_deg = math.degrees(lat)
        lon_deg = math.degrees(lon)
        
        return (lat_deg, lon_deg, alt)
    
    def get_telemetry(self) -> dict:
        lat, lon, alt = self.get_lat_lon_alt()
        
        return {
            "state": self.state.value,
            "time": self.t,
            "mission_time": self._mission_elapsed_time,
            "latitude": lat,
            "longitude": lon,
            "altitude": alt,
            "roll": math.degrees(self.attitude.roll),
            "pitch": math.degrees(self.attitude.pitch),
            "yaw": math.degrees(self.attitude.yaw),
            "roll_rate": self.attitude.roll_rate,
            "pitch_rate": self.attitude.pitch_rate,
            "yaw_rate": self.attitude.yaw_rate,
            "velocity": self.orbital.orbital_velocity(),
            "semi_major_axis": self.orbital.semi_major_axis,
            "inclination": self.orbital.inclination,
            "raan": self.orbital.raan,
            "true_anomaly": self.orbital.true_anomaly
        }


def run_simulation(duration: float = 300.0, publish: bool = False, 
                   broker_host: str = "127.0.0.1", broker_port: int = 5555):
    import json
    import socket
    import time
    
    sim = CubeSatSimulator()
    
    publisher = None
    if publish:
        try:
            publisher = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            publisher.connect((broker_host, broker_port))
            
            msg = {"type": "REGISTER", "component_type": "cubesat_sim"}
            publisher.sendall((json.dumps(msg) + "\n").encode())
            
            time.sleep(0.1)
            print(f"[SIM] Publishing to broker at {broker_host}:{broker_port}")
        except Exception as e:
            print(f"[SIM] Could not connect to broker: {e}")
            publisher = None
    
    print("\n" + "="*60)
    print("  CubeSat Full Mission Simulation")
    print("="*60)
    print(f"States: LAUNCH -> BOOT -> DETUMBLE -> NOMINAL")
    print("="*60 + "\n")
    
    print(f"{'Time':>8}  {'State':>12}  {'Lat':>10}  {'Lon':>10}  {'Alt':>8}  {'Roll':>10}")
    print("-" * 70)
    
    last_print = 0.0
    
    try:
        while sim.t < duration:
            telemetry = sim.update()
            
            if sim.t - last_print >= 1.0:
                print(f"{sim.t:>8.1f}  {telemetry['state']:>12}  "
                      f"{telemetry['latitude']:>10.2f}  {telemetry['longitude']:>10.2f}  "
                      f"{telemetry['altitude']:>8.1f}  {telemetry['roll']:>10.2f}")
                last_print = sim.t
            
            if publisher:
                orbital_msg = {
                    "type": "PUBLISH",
                    "topic": "orbital_state",
                    "data": {
                        "latitude": telemetry["latitude"],
                        "longitude": telemetry["longitude"],
                        "altitude": telemetry["altitude"],
                        "velocity": telemetry["velocity"],
                        "simulation_time": telemetry["time"],
                        "roll": telemetry["roll"],
                        "pitch": telemetry["pitch"],
                        "yaw": telemetry["yaw"],
                        "source": "simulation"
                    }
                }
                try:
                    publisher.sendall((json.dumps(orbital_msg) + "\n").encode())
                except:
                    pass
                
                telemetria_msg = {
                    "type": "PUBLISH",
                    "topic": "telemetry",
                    "data": {
                        "obc_state": telemetry["state"],
                        "uptime": telemetry["mission_time"],
                        "cpu_usage": 25.0 if telemetry["state"] == "nominal" else 50.0,
                        "memory_usage": 45.0,
                        "roll": telemetry["roll"],
                        "pitch": telemetry["pitch"],
                        "yaw": telemetry["yaw"],
                        "temperature": 25.0,
                        "battery_voltage": 3.7,
                        "sensors": {
                            "imu_valid": True,
                            "mag_valid": True,
                            "temp_valid": True
                        },
                        "error_count": 0,
                        "command_count": 0,
                        "packet_id": int(sim.t * 10) % 1000
                    }
                }
                try:
                    publisher.sendall((json.dumps(telemetria_msg) + "\n").encode())
                except:
                    pass
            
            time.sleep(0.05)
    
    except KeyboardInterrupt:
        print("\n[SIM] Interrupted")
    
    if publisher:
        publisher.close()
    
    print(f"\n[SIM] Simulation complete at t={sim.t:.1f}s")
    print(f"[SIM] Final state: {sim.state.value.upper()}")


if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description="CubeSat Full Mission Simulation")
    parser.add_argument("--duration", type=float, default=300.0,
                        help="Simulation duration in seconds")
    parser.add_argument("--publish", action="store_true",
                        help="Publish to broker")
    parser.add_argument("--broker-host", type=str, default="127.0.0.1",
                        help="Broker host")
    parser.add_argument("--broker-port", type=int, default=5555,
                        help="Broker port")
    
    args = parser.parse_args()
    
    run_simulation(duration=args.duration, publish=args.publish,
                   broker_host=args.broker_host, broker_port=args.broker_port)
