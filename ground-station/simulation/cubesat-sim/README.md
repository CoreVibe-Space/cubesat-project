# CubeSat HIL Simulator

Kinematic and environmental simulation for CubeSat HIL testing: attitude
dynamics, magnetic field and magnetorquer torque, power/EPS, thermal model,
sensor emulation, and the HIL serial interface. Emission of telemetry to the
broker and the realtime HIL pipeline are provided here as well.

## Files

| File | Purpose |
|------|---------|
| `hil_simulator.py` | Main HIL simulator loop, actuator interface and JSONL logging |
| `attitude_dynamics.py` | Attitude and rate dynamics (RK2) |
| `magnetic_model.py` | IGRF/dipole magnetic field and magnetorquer torque |
| `power_model.py` | Electrical power system and battery state of charge |
| `thermal_model.py` | Orbital thermal model |
| `hil_interface.py` | Serial/stub actuator interface |
| `sensor_emulator.py` | IMU, magnetometer and temperature emulation |
| `plot_telemetry.py` | JSONL telemetry plotting |
| `realtime_hil.py` | Ground-station/mock telemetry pipeline with `GpsHybrid` and broker publishing |
| `cubesat_full_sim.py` | Legacy standalone mission-lifecycle simulation (not started by the launcher) |

## Usage

Run from this directory:

```bash
python hil_simulator.py [options]
```

### Options

| Flag | Description |
|------|-------------|
| `--stub` | Use the stub actuator interface (no serial port) |
| `--port PORT` | Serial port for the actuator interface |
| `--baud RATE` | Serial baud rate (default `115200`) |
| `--scenario NAME` | `detumble`, `step`, `momentum_sat`, `zero` |
| `--duration SECONDS` | Simulation duration |
| `--log FILE` | Write JSONL telemetry log |
| `--list-ports` | List available serial ports |
| `--enable-sensors` | Enable sensor emulation |
| `--no-igrf` | Use dipole magnetic model instead of IGRF |
| `--no-sensor-noise` | Disable sensor noise |
| `--beta-angle DEG` | Sun/beta angle for the orbital environment |

Example:

```bash
../../../.venv/bin/python hil_simulator.py \
  --scenario detumble --duration 60 --log run.jsonl
```

## Realtime HIL pipeline

`realtime_hil.py` consumes satellite telemetry (mock or ground-station serial),
optionally fuses it with the simulation, publishes to the broker, and logs
JSONL:

```bash
../../../.venv/bin/python realtime_hil.py --mock --publish --duration 30
../../../.venv/bin/python realtime_hil.py --gs --port /dev/ttyACM0 --publish
```

Useful flags: `--mock`, `--gs`, `--port`, `--publish`, `--broker-host`,
`--broker-port`, `--fusion {init,sync,compare}`, `--sync-interval`,
`--duration`, `--log`, `--no-log`, `--list-ports`.

## Telemetry log fields

`hil_simulator.py` writes JSONL records whose base keys are:

| Key | Meaning |
|-----|---------|
| `t` | Simulation time (s) |
| `euler_deg` | Attitude Euler angles (degrees) |
| `rates_deg_s` | Body rates (degrees/s) |
| `rw_torque_Nm` | Reaction-wheel torque (N·m) |
| `mtq_dipole_Am2` | Magnetorquer dipole moment (A·m²) |
| `B_body_nT` | Body-frame magnetic field (nT) |
| `lat`, `lon` | Sub-satellite latitude/longitude (degrees) |

Optional keys:

- Power: `power_soc`, `power_state`, `power_generated_W`, `power_consumed_W`
- Thermal: `thermal_temp_C`, `thermal_state`, `thermal_gain_W`, `thermal_loss_W`
- Sensors: `imu_accel_m_s2`, `imu_gyro_rad_s`, `mag_body_ut`, `temperature_C`

`realtime_hil.py` logs `t`, `sim_euler_deg`, `sim_rates_deg_s`, and when real
data is present `real_euler_deg` and `real_rates_deg_s`.

## Tests

From this directory:

```bash
../../../.venv/bin/python -m pytest tests
```

The suite covers the attitude, magnetic, power, thermal, sensor, interface,
logging and simulator modules.
