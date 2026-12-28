# Interface Control Document (ICD)

This document defines the external and internal interfaces used by the
ground-station software, HIL terminal, simulator, and dashboard. Schema changes
must update this document and the corresponding tests.

## 1. Serial Interfaces

### 1.1 Pico ↔ HIL terminal (USB serial)

- Default serial settings: **115200 baud, 8N1** (`pico_comm.py`).
- Newline-delimited text telemetry (debug stream; example):

```text
[telemetry] Tx mode=3 att=[-0.1,0.0,-1.6] temp=30.0 lux=110.8 batt=4456mV bus=4464mV flags=0x1F
```

  `att` is roll/pitch/yaw in radians (or degrees depending on parser path);
  `flags` bit definitions: `0x01` IMU valid, `0x02` temperature valid,
  `0x04` humidity valid, `0x08` lux valid, `0x10` RTC valid, bits 5–7 energy
  state; `mode` uses FlightMode values (0 BOOT, 1 SAFE, 2 DETUMBLE,
  3 NOMINAL, 4 DIAGNOSTIC, 5 PAYLOAD). `batt` is the EPS battery voltage
  reported by the OBC (GPIO26/ADC0 divider in the 1S window, otherwise INA219
  fallback); `bus` is the INA219 0x40 system-bus voltage.
- Binary framing (`protocol_binary.py`):

```text
[SYNC=0xEB][SEQ][LEN][TYPE][PAYLOAD...][CRC16]
```

  `SEQ` 1 byte, `LEN` 1 byte (payload length), `TYPE` 1 byte, `CRC16` is
  CRC-16/CCITT (init `0xFFFF`) over `SEQ+LEN+TYPE+PAYLOAD`. Packet types:
  0x01 TELEMETRY, 0x02 COMMAND, 0x03 ACK, 0x04 NACK, 0x05 HOUSEKEEPING,
  0x06 HEARTBEAT, 0x07 SYNC, 0x08 ERROR_REPORT. Command IDs: 1 ECHO,
  2 REBOOT, 3 SET_MODE, 4 PAYLOAD_CAPTURE, 5 GET_PARAM, 6 SET_PARAM.

### 1.2 Ground Station MCU ↔ realtime HIL (serial)

`realtime_hil.py --gs --port <dev>` reads newline-delimited lines (default
9600 baud) in any of these forms:

- Human-readable: `Mode=3 Roll=-1.40 Pitch=0.60 Yaw=-1.30 IMU=OK Temp=25.0 ...`
- HC-12 JSON: `[JSON]{"ts":...,...}` (see §2)
- Pico text: `[telemetry] mode=... att=[...] flags=0x...`
- `[TLM] m=... a=... t=...` compact format.

The GS MCU decodes the OBC binary telemetry frame `[0xAA][0x55][64-byte
telemetry_packet_t]` into `>Mode=... Roll=... Pitch=... Yaw=... IMU=...`
lines and parses text command responses. A 20 ms quiet-line timeout resets a
partial binary frame so the parser realigns after a mid-frame reset. Command
responses are relayed as `[CMD] ...` lines; in particular `POWER_TEST` returns
`[CMD] POWER: reading INA219...` then `[CMD] POWER: V=<mV> mV, I=<mA> mA,
P=<mW> mW`, and `SOLAR_TEST` returns `[CMD] SOLAR: reading solar INA219...`
then `[CMD] SOLAR: V=<mV> mV, I=<mA> mA, P=<mW> mW`.

## 2. HC-12 JSON Telemetry Packet

Wire prefix: `[JSON]` followed by compact JSON. CRC is CRC-8 with polynomial
`0x07`, initial value `0x00`, no final XOR, computed over the ASCII JSON bytes
before the `"c"` field is appended; `"c"` is two uppercase hex digits.

| Key | Type | Unit / meaning |
|-----|------|----------------|
| `ts` | int | Timestamp (ms) |
| `m` | int | Flight mode (0–5) |
| `a` | [float,float,float] | Roll, pitch, yaw (degrees) |
| `t` | float | Temperature (°C) |
| `h` | float | Humidity (%) |
| `l` | float | Lux |
| `g` | [float,float,float] | GPS latitude, longitude, altitude |
| `v` | int | GPS fix valid (0/1) |
| `s` | int | Satellites in view |
| `p` | [int,int,int] | Voltage (mV), current (mA), power (mW) |
| `sx` | float | Sun sensor X |
| `sy` | float | Sun sensor Y |
| `sol` | int | Solar current (mA) |
| `bat` | int | Battery state of charge (0–100%, simulated unless noted) |
| `b` | int | Raw battery-sense voltage (mV), optional (OBC EPS: GPIO26/ADC0 divider when inside the 2.5–4.35 V 1S window, otherwise INA219 bus voltage) |
| `sp` | [int,int,int] | Solar voltage (mV), current (mA), power (mW), optional |
| `f` | int | Flags bitmask |
| `c` | string | CRC-8 hex |

The server may estimate `obc_battery_soc` from `b` using an approximate 1S
LiPo curve when the reading is a plausible cell voltage (2.5–4.35 V); readings
outside that range (for example a 5 V boost rail) are left without a SoC.
The dashboard shows `obc_battery_soc` for the main battery charge display when
present, falling back to `bat` (simulated) and then voltage-based estimation.
Broker-path socket emits (`telemetry`) include `obc_battery_soc` alongside the
stored `/api/latest` record.
The OBC firmware divider factor is field-calibrated (2.12 as of 2026-12-27:
`V_batt = 2.84 V`, `V_ADC(GP26) = 1.34 V`); recalibrate it with a simultaneous
DMM reading whenever the divider changes.

Example:

```text
[JSON]{"ts":1777141445,"m":2,"a":[0.0,0.0,0.0],"t":25.5,"h":60,"l":50000,"g":[-34.6,-58.4,400.0],"v":1,"s":8,"p":[3700,400,1480],"sx":0.8,"sy":0.6,"sol":185,"bat":85,"f":35,"c":"A3"}
```

## 3. Broker Protocol (TCP, default port 5555)

Newline-delimited JSON messages. Envelope fields are `type`, `topic` (for
publish/subscribe), `data`, and optional `sender`/`timestamp` added by the
broker on publish. Topics: `telemetry`, `commands`, `orbital_state`,
`orbital_propagator`, `sensor_data`, `ground_station`, `command_responses`.

| Message | Request fields | Response / broker behavior |
|---------|----------------|----------------------------|
| `REGISTER` | `type`, `component_type`, optional `component_name`, `version`, `timestamp` | ACK; assigns client id |
| `SUBSCRIBE` | `type`, `topic` | `ACK` or `NACK` for unknown topic |
| `UNSUBSCRIBE` | `type`, `topic` | `ACK` or `NACK` for unknown topic |
| `PUBLISH` | `type`, `topic`, `data` | Forwarded to subscribers (excluding sender) with `sender` and ISO `timestamp` |
| `HEARTBEAT` | `type` | Broker tracks liveness; periodically emits heartbeat messages |
| `ACK` / `NACK` | `type`, `message` or `error`, `timestamp` | Sent by broker in response to requests |

The broker also supports `DEREGISTER`, `COMMANDS`, `ERROR` message types and a
`system` topic for broadcast notices.

## 4. REST and Dashboard API

Default base URL: `http://localhost:5000`. The server has no authentication and
is intended for local/trusted lab use.

| Method | Path | Request | Response |
|--------|------|---------|----------|
| GET | `/` and `/dashboard` (also `/dashboard/`, `/index.html`) | — | Dashboard HTML |
| GET | `/api/health` | — | `{"status":"healthy"}` |
| GET | `/api/telemetry` | — | JSON list of stored telemetry (store max 1000) |
| POST | `/api/telemetry` | `{"packet":"[JSON]...","obc_battery_soc":85,"is_real_hardware":true}` (also raw text body) | `{"status":"ok","message":...,"timestamp":...}`; 400 on parse/CRC error |
| GET | `/api/latest` | — | Latest telemetry with propagator GPS fallback, or `{"error":"No telemetry"}` |
| POST | `/api/command` | `{"command":"STATUS"}` | `{"status":"success","command":"STATUS"}` or error |
| GET | `/api/responses` | optional `?since=INDEX` | List of command responses (or empty list) |
| DELETE | `/api/responses` | — | `{"status":"cleared"}` |
| POST | `/api/response` | `{"response":"..."}` | `{"status":"success"}` |
| GET | `/api/metrics` | — | Server metrics JSON |

WebSocket (Socket.IO when available) emits `telemetry` and
`command_response`; the dashboard currently uses HTTP polling of `/api/latest`
every second.

## 5. Telemetry Log Files (JSONL)

- `hil_simulator.py`: `t`, `euler_deg`, `rates_deg_s`, `rw_torque_Nm`,
  `mtq_dipole_Am2`, `B_body_nT`, `lat`, `lon`; optional power
  (`power_soc`, `power_state`, `power_generated_W`, `power_consumed_W`),
  thermal (`thermal_temp_C`, `thermal_state`, `thermal_gain_W`,
  `thermal_loss_W`), and sensor (`imu_accel_m_s2`, `imu_gyro_rad_s`,
  `mag_body_ut`, `temperature_C`) fields.
- `realtime_hil.py`: `t`, `sim_euler_deg`, `sim_rates_deg_s`, and `real_euler_deg`,
  `real_rates_deg_s` when real telemetry is present.

## 6. Change Control

Wire-protocol or API changes require: updating this ICD, updating the
corresponding parser/producer tests, and noting the change in `CHANGELOG.md`.
