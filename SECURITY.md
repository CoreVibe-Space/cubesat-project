# Security Policy

## Supported Scope

This policy covers the **CoreVibe Space CubeSat Project** repository:
flight software (`flight-software/cubesat-obc/` submodule and
`flight-software/actuator-emulator/`), ground-station software
(`ground-station/`), HIL and simulation tooling, and integration tests
(`tests/`).

## Supported Versions

Only the `main` branch receives security fixes. Development branches and release
tags are provided as-is.

| Branch | Supported |
|--------|-----------|
| `main` | Yes |
| Other branches | No |

## Reporting a Vulnerability

**Do not open a public GitHub issue for security vulnerabilities.**

Report privately through one of these channels:

- **GitHub Security Advisories**: [Report a vulnerability](https://github.com/CoreVibe-Space/cubesat-project/security/advisories/new)
- **Email**: [contact@corevibespace.dpdns.org](mailto:contact@corevibespace.dpdns.org)

Please include the affected component and commit, steps to reproduce, impact,
and any proof-of-concept details needed to validate the report. Do not include
real credentials, private keys, or third-party personal data.

## What to Expect

This is a volunteer-maintained open-source project and there is no guaranteed
response SLA. Maintainers will acknowledge valid reports, assess impact, and
coordinate a fix and disclosure timeline with the reporter on a best-effort
basis. Public disclosure is requested only after a fix or mitigation is
available, unless the reporter and maintainers agree otherwise.

## Out of Scope

The following are generally out of scope for this repository:

- Vulnerabilities in third-party dependencies (FreeRTOS-Kernel, libcsp,
  pico-sdk, TinyUSB, Python packages). Report those to their upstream
  maintainers; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
- Denial of service in local simulation or test environments.
- Physical security of ground-station hardware or the CubeSat platform.
- Social engineering attacks.
- Issues that require physical access to the OBC/SWD/JTAG during development.

## Security Notes for This Project

- Ground-station software is a set of local desktop/HIL processes; the broker,
  REST API, and dashboard bind to localhost by default and have no
  authentication layer. Do not expose them to untrusted networks.
- The broker protocol, serial links, and dashboard API are designed for a
  trusted lab environment. Treat captured telemetry logs as potentially
  sensitive mission data.
- The `flight-software/cubesat-obc` firmware submodule has its own repository
  and security process.
