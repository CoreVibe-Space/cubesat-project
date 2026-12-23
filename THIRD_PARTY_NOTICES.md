# Third-Party Notices

This project is licensed under the MIT License (see [LICENSE](LICENSE)). It
uses third-party software whose licenses are listed below. This notice is
informational; the authoritative license text for each component is shipped
with that component.

## Python runtime dependencies

Listed in `requirements.txt`:

| Package | License |
|---------|---------|
| numpy | BSD-3-Clause |
| pyserial | BSD-3-Clause |
| matplotlib | Matplotlib License (PSF-based) |
| pynmea2 | MIT |
| ppigrf | MIT |
| crcmod | MIT |
| pyglet | BSD-3-Clause |
| arcade | MIT |
| sgp4 | MIT |
| astropy | BSD-3-Clause |
| plotly | MIT |
| dash | MIT |
| flask | BSD-3-Clause |
| flask-socketio | MIT |
| requests | Apache-2.0 |
| pyvista | MIT |

## Python development dependencies

Listed in `requirements-dev.txt` / `pyproject.toml` optional `dev` extras:

| Package | License |
|---------|---------|
| hypothesis | MPL-2.0 |
| pytest | MIT |
| pytest-cov | MIT |
| pytest-mock | MIT |
| black | MIT |
| flake8 | MIT |
| mypy | MIT |

## Embedded software submodule

`flight-software/cubesat-obc` is maintained as a separate repository and is
licensed under the MIT License. It bundles third-party components under its
`third_party/` directory:

| Component | Location in submodule | License |
|-----------|-----------------------|---------|
| FreeRTOS-Kernel | `third_party/FreeRTOS-Kernel` | MIT |
| libcsp | `third_party/libcsp` | MIT |
| pico-sdk (includes TinyUSB) | `third_party/pico-sdk` | BSD-3-Clause |

Refer to the `LICENSE` files inside each third-party directory for the full
license texts and copyright notices.
