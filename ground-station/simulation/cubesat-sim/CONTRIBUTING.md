# Contributing to CubeSat-Sim

Thank you for your interest in contributing to CubeSat-Sim! This project is designed for maintainable engineering development with a strong emphasis on test coverage, simulation fidelity, and quality checks.

## Getting started

1. Fork the repository and create a feature branch off `main` (e.g., `feature/your-topic`).
2. Install dependencies:
   ```bash
   pip install -r requirements.txt -r requirements-dev.txt
   ```
3. Use Docker for consistent environment:
   ```bash
   docker build -t cubesat-sim .
   docker run --rm -v "$PWD":/app -w /app cubesat-sim pytest --maxfail=1 --disable-warnings -q --cov=./ --cov-report=term-missing
   ```

## Testing

- Unit tests are in `tests/`
- Run all tests:
  ```bash
  python -m unittest discover tests
  ```
- Check coverage:
  ```bash
  pytest --cov=./ --cov-report=term-missing
  ```

## Lint

- `flake8 .`
- `black --check .`
- `mypy .`

## Documentation

- Keep README and docs up to date when adding features.
- Add tests for new behavior, including new simulation scenarios or plotting behavior.

## Pull Request Process

1. Open a PR targeting `main`.
2. Include summary and test validation steps.
3. Once CI passes, request review.
