# CubeSat HIL Simulator

Port of `attitude_dynamics.c` + IGRF model for Hardware-in-the-Loop (HIL) testing.

## Files

| File | Description |
|---|---|
| `attitude_dynamics.py` | Port of `attitude_dynamics.c` — RK2 integration |
| `magnetic_model.py` | IGRF-13 (fallback simple dipole) + magnetorquer torque |
| `hil_interface.py` | Serial interface to actuator emulators |
| `hil_simulator.py` | Main HIL loop (20 Hz) |
| `plot_telemetry.py` | Post-sim telemetry visualization from `.jsonl` logs |

## Installation

```bash
pip install -r requirements.txt
```

## Usage

### Stub mode (no hardware — development)

```bash
# Detumble scenario (high initial angular rates)
python hil_simulator.py --stub --scenario detumble --duration 120

# Step attitude command scenario
python hil_simulator.py --stub --scenario step --duration 60

# Momentum wheel saturation scenario
python hil_simulator.py --stub --scenario momentum_sat --duration 180
```

### Serial mode (with Arduino/Pico emulator)

```bash
# List serial ports
python hil_simulator.py --list-ports

# Connect emulator and run scenario
python hil_simulator.py --port /dev/ttyUSB0 --scenario detumble
```

### Visualize results

```bash
python plot_telemetry.py hil_log_detumble_20260314_120000.jsonl
```

## Serial protocol (emulator -> PC)

JSON line at 20 Hz, 115200 baud:

```json
{"rw": [0.0005, -0.0003, 0.0001], "mtq": [0.05, 0.0, -0.02], "ts": 123456}
```

- `rw`: reaction wheel torques [N·m] per axis
- `mtq`: magnetorquer dipole [A·m²] per axis
- `ts`: OBC timestamp [ms]

## Test scenarios

| Scenario | Description | Verified requirements |
|---|---|---|
| `zero` | Zero initial conditions | Baseline stability |
| `detumble` | High angular rates | FR-6, FR-9, B-dot |
| `step` | Attitude step command | FR-4, T-CLS-01..06 |
| `momentum_sat` | Saturation of reaction wheels | FR-5, T-MDT-01..05 |

## Architecture diagram

> Add optional image in `docs/architecture.png` for visual diagram.

```
┌────────────────────┐
│ hil_simulator.py   │
│ (main loop)        │
└─────────┬──────────┘
          │
 ┌────────┴─────────┐
 │                  │
▼▼                ▼▼
attitude_      magnetic_
dynamics.py    model.py
▼▼                ▼▼
hil_interface.py  plot_telemetry.py
```

## Dependency table

| Package      | Purpose                        |
|-------------|-----------------------------------|
| numpy       | Numerical computation            |
| pyserial    | Serial communication (hardware)   |
| matplotlib  | Plotting telemetry               |
| ppigrf      | IGRF-13 magnetic model (optional)|

## Log format `.jsonl`

Each line is JSON with:
- `t`: time (s)
- `euler_deg`: Euler angles [roll, pitch, yaw] (°)
- `rates_deg_s`: angular rates (°/s)
- `rw_torque`: reaction wheel torque (N·m)
- `mtq_dipole`: magnetorquer dipole (A·m²)
- `B_body`: body-frame magnetic field (T)
- `lat`, `lon`: orbital position (°)

## Extension guide

To add new models, scenarios or hardware support:
1. Add a new model file in the repo root.
2. Import and hook it into `hil_simulator.py`.
3. Add scenario details in `SCENARIOS`.
4. Document behavior in this README.

## Running tests

```bash
python -m unittest discover tests
```

## Docker-based development

Build image:

```bash
docker build -t cubesat-sim .
```

Run tests + coverage + lint:

```bash
docker run --rm -v "$PWD":/app -w /app cubesat-sim
```

Run just tests (interactive container):

```bash
docker run --rm -v "$PWD":/app -w /app -it cubesat-sim bash
pytest --cov=./ --cov-report=term-missing
```

### Lint commands

```bash
flake8 .
black --check .
mypy .
```

---

For more detail, consult module docstrings and in-code comments.
