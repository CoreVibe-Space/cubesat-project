#!/bin/bash
set -e

echo "Running CubeSat tests..."

# Run linting
echo "Running flake8..."
flake8 . --count --select=E9,F63,F7,F82 --show-source --statistics || true

echo "Checking code formatting..."
black --check . || true

echo "Running type checks..."
mypy . || true

# Run tests
echo "Running pytest..."
pytest tests/ -v --cov=. --cov-report=term-missing

echo "Tests complete!"
