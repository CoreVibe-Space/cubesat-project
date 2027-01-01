# Reaction Wheel Bench Wiring — 3× L298N + N20 (Step 1)

Bench wiring for the reaction-wheel (RW) actuator path using **three L298N
H-bridge modules (one per motor)** and **N20 6 V 100 rpm DC micromotors**,
starting **without** per-axis current sensors and pre-provisioned for a later
**one INA219 per motor** step.

- Date: 2026-12-31
- Status: bench plan — not yet validated (HW-017 pending)
- Baseline: 3× TB6612FNG is the design driver (see
  [ICD-OBC-001](../flight-software/cubesat-obc/docs/ecss/design/ICD-OBC-001.md) §9.1,
  [BASELINE_STATUS](../flight-software/cubesat-obc/docs/project/BASELINE_STATUS.md) §4.2);
  this bench substitutes L298N on the same pin map and firmware convention.
- Pin map source: `flight-software/cubesat-obc/config/pico_pins.h`
- Output layer: `flight-software/cubesat-obc/src/actuators/actuator_output.c`

## 1. Signal map (one L298N per axis, channel A only)

| Axis | Pico GPIO | L298N module | Notes |
|---|---|---|---|
| RW1 | GPIO10 → IN1 | Module 1, channel A | PWM (`RW1_PWM`) |
| RW1 | GPIO6 → IN2 | Module 1, channel A | DIR (`RW1_DIR`) |
| RW2 | GPIO11 → IN1 | Module 2, channel A | PWM (`RW2_PWM`) |
| RW2 | GPIO20 → IN2 | Module 2, channel A | DIR (`RW2_DIR`) |
| RW3 | GPIO12 → IN1 | Module 3, channel A | PWM (`RW3_PWM`) |
| RW3 | GPIO21 → IN2 | Module 3, channel A | DIR (`RW3_DIR`) |
| All | GPIO13 → ENA (×3) | All modules | `ACTUATOR_ENABLE` (active high) |
| — | OUT1 / OUT2 | Channel A | → N20 motor terminals |

Per module: **remove the ENA/ENB jumpers**, tie ENB, IN3 and IN4 to GND,
leave OUT3/OUT4 unconnected (channel B unused).

Why IN1=PWM and IN2=DIR (no firmware change): the firmware emits, per axis,
`c>0 → DIR=0, duty=c`; `c<0 → DIR=1, duty=1-|c|`; `c=0 → DIR=0, duty=0`
(`command_axis()` in `actuator_output.c`). With ENA=1 the L298N channel
truth table matches the expected convention (`IN1,IN2`: `10`=forward,
`01`=reverse, `00`/`11`=brake; ENA=0 → outputs off). Note: at `c=0` the
L298N brakes (00) where the TB6612 coasts; with ENA=0 the bridge is released.

### Why PWM goes on IN1 instead of ENA

The L298N datasheet truth table allows PWM on an IN pin with ENA held high;
the typical application instead puts PWM on ENA because it assumes two
separate direction GPIOs (`IN1`, `IN2`) per motor. This design has only
**one PWM + one DIR pin per axis** (Option A pin map in `pico_pins.h`, sized
for the TB6612FNG where `AIN1`=PWM and `AIN2`=DIR with the reverse inverted
duty `1-|c|`). With a single DIR line, the only way to reach all four bridge
states is to PWM IN1 and switch IN2, so the wiring mirrors `command_axis()`
exactly.

The canonical ENA-based scheme would need, per axis, two complementary
direction levels (`IN1`/`IN2` = DIR/`!DIR`) from the single DIR GPIO — an
inverter per axis (e.g. a 74HCT04/74LVC04 hex inverter shared by the three
axes) — plus a firmware change (`duty=|c|` instead of `1-|c|` for reverse)
and a different use of `ACTUATOR_ENABLE`, since ENA would no longer be the
static enable (it would have to gate the 5 V actuator rail through a
MOSFET/load switch). It is a valid future option, but it costs hardware and
firmware changes for no functional gain on the bench. Note that the two
schemes differ in the off phase of PWM: TB6612 `AIN1,AIN2`=`00` coasts,
while L298N `IN1,IN2`=`00` brakes.

`ENA` is wired to `ACTUATOR_ENABLE` (GPIO13), **not** left on the 5 V jumper:
this keeps the SAFE state (`ACTUATOR_ENABLE=0`) able to disable the bridge
even if an IN pin is stuck. Keep the external 10 kΩ pull-down on GPIO13.

`ENA` is wired to `ACTUATOR_ENABLE` (GPIO13), **not** left on the 5 V jumper:
this keeps the SAFE state (`ACTUATOR_ENABLE=0`) able to disable the bridge
even if an IN pin is stuck. Keep the external 10 kΩ pull-down on GPIO13.

## 2. Power

```
5 V bus (MT3608) ──┬── Pico VSYS ── 3V3 ── I2C/INA logic (future)
                   ├── L298N "+5V" (logic) ×3   [onboard 78M05 jumper REMOVED]
                   └── per-axis branch: 5V bus → Jx → L298N "12V" (VM)   [×3]
GND: Pico, all L298N modules, 5 V bus and battery common
```

- **Remove the onboard 5 V regulator jumper on every L298N** (the 78M05 needs
  ≥7 V on VM). Feed `+5V` (logic) from the 5 V bus, and VM (`12V` terminal)
  also from the 5 V bus.
- Decoupling per module: **470 µF + 100 nF** across VM–GND, close to the
  module; add 470–1000 µF bulk at the 5 V bus entry.
- L298N output drop is ~1.4–2 V, so the N20 sees ~3.3–3.6 V → roughly
  55–60 rpm and reduced torque versus the 6 V rating.
- Current budget: N20 6 V 100 rpm stall ~0.4–0.8 A per motor; L298N handles
  2 A/channel, but the MT3608 5 V bus is rated 2 A — three simultaneous stalls
  can sag the bus. Limit duty/sequence bench tests and monitor total current
  with the existing EPS INA219 (0x40).

### Pre-provisioning for the next step (INA per motor)

Each axis branch includes a 2-pin break **Jx** (J1/J2/J3), bridged with a
jumper/wire today:

```
5V bus ──→ Jx (bridged) ──→ L298N VM        (now)
5V bus ──→ INA VIN+ ──shunt── VIN− ──→ L298N VM   (later, same two wires)
```

Also fit an accessible **I2C expansion header** (3V3, GND, SDA/SCL) on the
stack (existing I2C0: SDA=GPIO4, SCL=GPIO5) and reserve room for a TCA9548A
mux.

## 3. Next step — one INA219 per motor

INA219 address pins only allow **0x40, 0x41, 0x44, 0x45**. Existing I2C0
occupancy:

| Address | Device |
|---|---|
| 0x40 | INA219 system bus (EPS) |
| 0x41 | INA219 solar (EPS) |
| 0x44 | SHT31 default (0x45 alternate) |
| 0x68 | MPU-6050 |
| 0x1E / 0x0D | HMC5883L / QMC5883L |

So three INA219 cannot have unique addresses on this bus. Options:

1. **TCA9548A I2C mux @0x70** — each INA219 at 0x40 behind its own channel
   (ch0=RW1, ch1=RW2, ch2=RW3). Recommended. With the two INA219 currently
   available, use ch0/ch1 now and add the third on ch2 later.
2. INA3221 (3-channel monitor, @0x42) — single chip, three shunts, if
   available.
3. INA226 — 16 addresses (0x40–0x4F), but check the breakout: most expose only
   A0/A1 (0x40–0x43), leaving only 0x42/0x43 free here.

Measurement point: high-side on each VM branch (`INA VIN+` from the 5 V bus,
`INA VIN−` to L298N VM), `VCC` to **3V3** (keeps I2C at 3.3 V), GND common,
SDA/SCL to the expansion header. Default 0.1 Ω shunt gives up to 3.2 A and
~0.1 mA resolution (80 mV drop at 0.8 A). This measures motor current plus
driver quiescent current, and ~0 when ENA is low.

Without a mux, a single INA219 can be placed on the common RW rail at 0x45
(if SHT31 stays on 0x44) for total RW current only.

Firmware work for this step: small TCA9548A channel-select write, three
`ina219_t` instances via `ina219_init_device()`, new telemetry fields
(`rw_current_mA[i]`, `rw_vm_mV[i]`) and a bench command.

## 4. Firmware notes before powering the motors

- **PWM frequency**: `pwm_hal.c` configures `clkdiv=76.1875` and
  `wrap=65535`, which at 150 MHz yields **~30 Hz** (not the 25 kHz claimed in
  `pwm_hal.h`; `PWM_HZ` is unused). L298N operates best at ~1–5 kHz; e.g.
  `clkdiv≈1.14` gives ~2 kHz. Validate on the bench before control tests.
- **Mode gating**: RW outputs are driven only in `FM_NOMINAL` and
  `FM_DIAGNOSTIC`; in `FM_DETUMBLE` the RW group is disabled, and any SAFE
  entry sets `ACTUATOR_ENABLE=0`, PWM duty 0 and DIR 0
  (`safety_outputs_apply()`).
- **N20 encoder**: the active pin map has no spare GPIOs (GPIO 0–22 and
  26–28 assigned; 23/24 CYW43, 25 LED). Encoder feedback would require an I2C
  GPIO expander (e.g. MCP23017 @0x20) or a pin-map change.

## 5. Bench checklist

1. Power off. Verify ENA/ENB jumpers removed; ENB/IN3/IN4 grounded; 78M05
   jumper removed; common GND; VM and +5V fed from the 5 V bus; decoupling
   fitted.
2. Check with motors disconnected: DIR pins low at boot, ENA low in SAFE,
   no 5 V on VM until the mode enables the rail.
3. Connect one N20 on RW1 and test in `FM_NOMINAL` only; confirm direction
   versus commanded polarity and low duty.
4. Verify SAFE/`ACTUATOR_ENABLE=0` cuts the bridge (motor coasts/freewheels).
5. Repeat for RW2 and RW3; watch total current on INA219 0x40 and keep
   within the 5 V bus 2 A budget.
6. Only then install the INA219/mux per §3 and expose telemetry.
