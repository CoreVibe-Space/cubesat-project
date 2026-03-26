# Changelog

## [Unreleased]

### Added
- Docker-based CI with test + lint + type checks
- `requirements-dev.txt` with pytest, pytest-cov, black, flake8, mypy
- GitHub Actions workflow: `.github/workflows/ci.yml`
- Unit tests for key modules:
  - `tests/test_attitude_dynamics.py`
  - `tests/test_hil_interface.py`
  - `tests/test_hil_simulator.py`
  - `tests/test_magnetic_model.py`
  - `tests/test_plot_telemetry.py`
- Updated `README.md` to English with usage, architecture, and development workflows
- Added `.flake8` and `pyproject.toml` calculations for formatting and type checking

### Changed
- `hil_simulator.py` scenario initialization and robust values for mypy compatibility
- `magnetic_model.py` type annotations for `Optional` datetime in `get_magnetic_field_ned`
- `hil_interface.py` explicit `Sequence` type for `set_stub_torque`

### Notes
- Current coverage baseline 50%; additional coverage targets:
  - `hil_simulator.py` 23% (need focused integration tests)
  - `plot_telemetry.py` 0% (now covered with tests)
