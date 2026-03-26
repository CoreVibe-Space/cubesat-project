# CubeSat Actuator Emulator

Hardware-in-the-loop emulator for CubeSat actuators (reaction wheels, magnetorquers).

## Structure

```
actuator-emulator/
├── firmware/     # Microcontroller firmware (Pico W)
├── hardware/     # PCB designs, schematics
└── README.md     # This file
```

## Components

- **Reaction Wheel**: PWM-controlled motor for attitude actuation
- **Magnetorquer**: Magnetic torquer coils for detumbling
- **Simulation**: Emulates actuator dynamics for HIL testing

## Usage

See firmware/README.md for microcontroller setup instructions.
