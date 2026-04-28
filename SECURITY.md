# Security Policy

## Project Scope

This policy applies to the **CubeSat Project** unified flight software, hardware-in-the-loop (HIL) testing, and simulation framework. Components covered:

- **Flight Software**: `flight-software/cubesat-obc/` (FreeRTOS-based OBC firmware for Raspberry Pi Pico 2W)
- **Ground Station**: `ground-station/` (HIL interface, orbit/attitude simulator)
- **Integration Tests**: `tests/` (HIL and simulation integration tests)

## Supported Versions

As this is aerospace flight software under active development, **only the `main` branch receives security updates**.

| Branch | Supported          |
|--------|-------------------|
| `main` | :white_check_mark: |
| `dev`  | :warning: (best-effort) |
| Other  | :x:               |

**Note**: Release tags may be created for mission milestones, but security patches are always applied to `main` first and backported only for critical mission-specific releases.

## Reporting a Vulnerability

### How to Report

**DO NOT** open public GitHub issues for security vulnerabilities.

Report security vulnerabilities via:
- **Email**: [security@cubesat-project.org](mailto:security@cubesat-project.org) (if configured)
- **GitHub Security Advisories**: Use the ["Report a vulnerability"](https://github.com/your-org/cubesat-project/security/advisories/new) tab in the Security section of this repository
- **Encrypted communication**: GPG key available upon request

### Response Timeline

| Phase | Timeline |
|-------|----------|
| Initial acknowledgment | Within **48 hours** |
| Triage and initial assessment | Within **1 week** |
| Status update (if under investigation) | Every **2 weeks** |
| Resolution or mitigation | **Case-by-case** (mission-critical issues: **72 hours**) |

### What to Expect

#### If the vulnerability is **ACCEPTED**:
1. You'll receive confirmation and a tentative fix timeline
2. We'll coordinate a private disclosure timeline with you
3. You may be credited in the security advisory (unless you prefer anonymity)
4. CVE assignment will be requested if the vulnerability affects downstream users

#### If the vulnerability is **DECLINED**:
1. You'll receive a detailed explanation of why it was not classified as a security issue
2. If appropriate, we may address it as a regular bug fix
3. You may request a second review by providing additional technical evidence

#### If the vulnerability is **OUT OF SCOPE**:
- Issues in third-party dependencies (FreeRTOS, mbedtls, pico-sdk) should be reported to their respective maintainers:
  - **FreeRTOS**: [FreeRTOS Security](https://www.freertos.org/security.html)
  - **mbedtls**: [TrustedFirmware Security](https://developer.trustedfirmware.org/w/mbedtls/security/)
  - **Raspberry Pi Pico SDK**: [Report via GitHub](https://github.com/raspberrypi/pico-sdk/security)

### Scope and Out of Scope

#### In Scope:
- Authentication/authorization bypasses in ground station software
- Buffer overflows or memory corruption in flight software
- Command injection in HIL interfaces
- Cryptographic weaknesses in communication protocols
- Improper input validation affecting flight dynamics calculations
- hardcoded credentials or weak secrets

#### Out of Scope:
- Third-party dependencies (see above)
- Denial of service in simulation environments (expected in testing)
- Physical security of ground station hardware
- Social engineering attacks
- Issues requiring physical access to the CubeSat (by design, OBC is accessible via SWD/JTAG during development)

## Security Considerations for Space Software

### Flight Software (OBC)
- Runs on **FreeRTOS** with limited memory protection
- Communicates via **UART/SPI/I2C** — physical access required for most attacks
- No network stack on current hardware (Raspberry Pi Pico 2W)
- Future: WiFi/BLE modules will require additional security review

### Ground Station
- Python-based HIL interface with serial communication
- Simulator runs locally (no network exposure by default)
- Ensure proper input validation for telemetry/command packets

### Hardware-in-the-Loop (HIL)
- Emulator runs on trusted local networks
- Physical access to serial ports required for exploitation
- Review `protocol_binary.py` and `pico_comm.py` for boundary checks

## Mission-Critical Classifications

| Severity | Impact | Response |
|----------|--------|----------|
| **CRITICAL** | Loss of attitude control, orbital insertion failure, hardware damage | **72 hours** |
| **HIGH** | Telemetry corruption, command injection, safe mode trigger | **1 week** |
| **MEDIUM** | Information disclosure, non-critical data manipulation | **1 month** |
| **LOW** | Debug endpoint exposure, verbose error messages | Next release |

## Recognition

Contributors who responsibly disclose valid security vulnerabilities may be acknowledged in:
- Security advisories (with permission)
- A `SECURITY-THANKS.md` file (if created)
- Mission post-launch reports (for significant findings)

---

**Last Updated**: April 2026  
**Policy Version**: 1.0
