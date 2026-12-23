# Contributing to CubeSat Project

Thanks for helping improve the CoreVibe Space CubeSat Project. Please read this
guide before opening an issue or pull request.

## Code of Conduct

All contributors must follow the [Code of Conduct](CODE_OF_CONDUCT.md).

## Security Reports

Do not report security vulnerabilities in public issues. See
[SECURITY.md](SECURITY.md) for private reporting channels.

## Development Setup

The project targets Python 3.12 on Linux and macOS.

```bash
# Recommended: create .venv and install runtime + dev dependencies
./scripts/bootstrap.sh

# Or manually
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
```

The `flight-software/cubesat-obc` firmware is a git submodule with its own
toolchain and repository; see its `README.md` for firmware builds.

## Tests and Checks

Run the root suite:

```bash
.venv/bin/python -m pytest tests/
```

Run the component suites from their directories:

```bash
(cd ground-station/simulation/cubesat-sim && ../../../.venv/bin/python -m pytest tests)
(cd ground-station/simulation && ../../.venv/bin/python -m pytest tests)
(cd ground-station/microservices && ../../.venv/bin/python -m pytest tests)
```

Static checks on changed Python files:

```bash
.venv/bin/black --check <files>
.venv/bin/flake8 <files> --select=E9,F63,F7,F82
.venv/bin/mypy .
```

## Guidelines

- Keep changes focused and include tests for behavior changes.
- Follow the existing module boundaries and public APIs; document intentional
  contract changes.
- Match the project's documentation language (English for technical artifacts).
- Run the relevant tests and checks before opening a pull request.
- Do not commit secrets, credentials, generated logs, or local environment files.
- Modules kept for compatibility or reference are marked in the module status
  table in [docs/architecture.md](docs/architecture.md); do not delete legacy
  modules without an explicit decision.

## Commits and Pull Requests

- Use clear Conventional Commit messages (for example `fix(gps): ...`,
  `docs: ...`, `test: ...`).
- Do not add AI attribution or `Co-Authored-By` trailers.
- Describe the problem, the change, and verification performed in the PR.
- Link related issues and note any hardware validation still pending.

## License

By contributing, you agree that your contributions are licensed under the MIT
License in [LICENSE](LICENSE). Third-party notices are listed in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
