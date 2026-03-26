# CubeSat HIL Terminal

Hardware-in-the-Loop interface for cubesat-obc running on Raspberry Pi Pico 2W.

## Features

- Real-time telemetry monitoring with auto-refresh
- 3D visualization using PyVista for attitude representation
- Command interface for flight mode changes and subsystem control
- GPS hybrid mode (real GPS + simulated trajectory)
- Video recording of 3D visualization
- Comprehensive data logging to CSV/JSON
- Automatic port detection for Pico connection
- Simulation mode for standalone testing

## Installation

```bash
pip install -r requirements.txt
```

### Requirements

- Python 3.9+
- pyserial (serial communication)
- pyvista (3D visualization)
- numpy (numerical operations)
- pynmea2 (NMEA GPS parsing)

### Hardware

- Raspberry Pi Pico 2W (running cubesat-obc firmware)
- USB serial connection
- Optional: GPS module (NMEA compatible)

## Usage

```bash
# Connect to Pico (auto-detect port)
python cubesat_hil.py

# Specify port manually
python cubesat_hil.py --port /dev/ttyACM0

# Simulation mode (no Pico required)
python cubesat_hil.py --sim

# With 3D visualizer
python cubesat_hil.py --viz

# Full featured mode
python cubesat_hil.py --port /dev/ttyACM0 --viz --log

# Enable data recording
python cubesat_hil.py --port /dev/ttyACM0 --log --log-dir ./data

# Specify GPS hybrid mode
python cubesat_hil.py --port /dev/ttyACM0 --gps-hybrid

# Record video
python cubesat_hil.py --port /dev/ttyACM0 --viz --record-video
```

### Command-Line Options

| Option | Description | Default |
|--------|-------------|---------|
| `--port SERIAL_PORT` | Serial port for Pico connection | auto-detect |
| `--baud BAUD` | Serial baud rate | 115200 |
| `--sim` | Run in simulation mode | false |
| `--viz` | Enable 3D visualization | false |
| `--log` | Enable data logging | false |
| `--log-dir DIR` | Log output directory | ./logs |
| `--gps-hybrid MODE` | GPS hybrid mode (realtime, simulated, blended) | simulated |
| `--record-video` | Record visualization to video | false |
| `--video-fps FPS` | Video recording framerate | 30 |

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                      CubeSat HIL Terminal                       │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│  ┌──────────────┐    ┌──────────────┐    ┌──────────────┐     │
│  │   CLI Args   │    │  GPS Hybrid  │    │   Telemetry  │     │
│  │   Parser     │    │   Manager    │    │    Parser    │     │
│  └──────┬───────┘    └──────┬───────┘    └──────┬───────┘     │
│         │                   │                   │              │
│         └───────────────────┼───────────────────┘              │
│                             │                                    │
│                    ┌────────▼────────┐                          │
│                    │   Core Module   │                          │
│                    │  (cubesat_hil)  │                          │
│                    └────────┬────────┘                          │
│                             │                                    │
│         ┌───────────────────┼───────────────────┐               │
│         │                   │                   │               │
│  ┌──────▼───────┐    ┌──────▼───────┐    ┌──────▼───────┐      │
│  │ Serial I/O   │    │  3D Visualizer│    │  Data Logger │      │
│  │  (Pico W)    │    │   (PyVista)   │    │  (CSV/JSON)  │      │
│  └──────────────┘    └──────────────┘    └──────────────┘      │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
                                │
                                ▼
┌─────────────────────────────────────────────────────────────────┐
│                      cubesat-obc (Pico 2W)                      │
│  ┌─────────┐  ┌─────────┐  ┌─────────┐  ┌─────────────────┐   │
│  │  ADCS   │  │  Power  │  │Comms    │  │     GPS         │   │
│  │(Attitude│  │(Battery │  │(Radio   │  │   (NMEA)        │   │
│  │ Control)│  │ Monitor)│  │ Telemetry)│  │                 │   │
│  └─────────┘  └─────────┘  └─────────┘  └─────────────────┘   │
└─────────────────────────────────────────────────────────────────┘
```

### Modules

#### cubesat_hil.py
Main entry point. Handles CLI argument parsing, initializes all modules, and runs the main loop.

#### core.py
Core HIL functionality including:
- Serial communication management
- Telemetry packet parsing
- Command encoding/decoding
- State machine for flight modes

#### gps_hybrid.py
GPS hybrid mode manager that blends real GPS data with simulated trajectories:
- **realtime**: Use actual GPS data when available
- **simulated**: Use generated trajectory only
- **blended**: Fuse real GPS with simulated for resilience

#### visualizer.py
PyVista-based 3D visualization:
- CubeSat attitude display
- Orbit visualization
- Ground station position
- Video recording capability

#### logger.py
Data logging to multiple formats:
- CSV for tabular telemetry
- JSON for structured data
- Automatic rotation and cleanup

#### protocol.py
Communication protocol definitions:
- Packet structure (header, payload, checksum)
- Command codes
- Telemetry message types
- Error handling

## GPS Hybrid Modes

The GPS hybrid system provides resilient positioning by combining real GPS data with simulated trajectories:

### Modes

| Mode | Behavior |
|------|----------|
| `realtime` | Uses actual GPS module data when available; falls back to simulation on signal loss |
| `simulated` | Uses generated trajectory (ephemeris-based orbit propagation) for testing |
| `blended` | Extended Kalman filter fusion of real + simulated for improved accuracy |

### Switching Modes

```python
from gps_hybrid import GPSHybrid

gps = GPSHybrid(mode='blended')
gps.set_mode('simulated')  # Switch to simulation
```

## Communication Protocol

### Packet Structure

```
[0xAA 0x55] [TYPE] [LENGTH] [PAYLOAD...] [CHECKSUM]
```

- **Header**: 0xAA 0x55 (2 bytes)
- **Type**: Message type (1 byte)
- **Length**: Payload length (1 byte)
- **Payload**: Data (0-255 bytes)
- **Checksum**: XOR of all previous bytes (1 byte)

### Message Types

| Type | Direction | Description |
|------|-----------|-------------|
| 0x01 | Pico → PC | Telemetry packet |
| 0x02 | PC → Pico | Command packet |
| 0x03 | Bidirectional | Ack/Nack response |
| 0x04 | Pico → PC | GPS data |
| 0x05 | PC → Pico | Mode change request |

### Commands

| Code | Command | Parameters |
|------|---------|------------|
| 0x10 | SET_MODE | mode: uint8 |
| 0x11 | RESET | - |
| 0x12 | GET_TELEMETRY | - |
| 0x20 | SET_ADCS_MODE | mode: uint8 |
| 0x21 | SET_TARGET | quaternion: float[4] |

## Troubleshooting

### Connection Issues

**Pico not detected:**
```bash
# Check available ports
python -m serial.tools.list_ports

# Verify USB permissions (Linux)
sudo usermod -a -G dialout $USER
```

**Baud rate mismatch:**
- Ensure baud rate matches Pico configuration (default: 115200)
- Try `--baud 9600` for older firmware

### GPS Issues

**No GPS fix:**
- Ensure GPS module is connected and powered
- Check NMEA output: `python -m serial.tools.miniterm /dev/ttyACM0 9600`
- Use simulation mode for testing without hardware

**Hybrid mode errors:**
- Verify GPS hybrid mode setting matches your hardware
- Check `gps_hybrid.log` for fusion filter diagnostics

### Visualization Issues

**PyVista window not appearing:**
- Ensure DISPLAY environment variable is set (Linux)
- Try `--record-video` to output to file instead

**Slow visualization:**
- Reduce `--video-fps` to 15
- Disable real-time telemetry updates during visualization

### Data Logging

**Logs not being written:**
- Check log directory permissions
- Verify `--log-dir` path exists
- Ensure disk space is available

## License

MIT License

Copyright (c) 2025 CubeSat HIL Contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
