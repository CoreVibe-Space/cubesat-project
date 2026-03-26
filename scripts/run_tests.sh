#!/bin/bash
set -e

echo "=========================================="
echo "CubeSat Project - Test Runner"
echo "=========================================="
echo ""

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

cd "$PROJECT_ROOT"

echo "Python version:"
python3 --version
echo ""

SHOW_HELP=false
RUN_UNIT=true
RUN_INTEGRATION=true
RUN_LINT=true
RUN_FORMAT=true
RUN_TYPE=true
RUN_COVERAGE=true
CLEAN=false

while [[ $# -gt 0 ]]; do
    case $1 in
        --unit-only)
            RUN_INTEGRATION=false
            RUN_LINT=false
            RUN_FORMAT=false
            RUN_TYPE=false
            shift
            ;;
        --integration-only)
            RUN_UNIT=false
            RUN_LINT=false
            RUN_FORMAT=false
            RUN_TYPE=false
            shift
            ;;
        --no-lint)
            RUN_LINT=false
            shift
            ;;
        --no-format)
            RUN_FORMAT=false
            shift
            ;;
        --no-type)
            RUN_TYPE=false
            shift
            ;;
        --no-coverage)
            RUN_COVERAGE=false
            shift
            ;;
        --clean)
            CLEAN=true
            shift
            ;;
        -h|--help)
            SHOW_HELP=true
            shift
            ;;
        *)
            echo "Unknown option: $1"
            SHOW_HELP=true
            shift
            ;;
    esac
done

if [ "$SHOW_HELP" = true ]; then
    echo "Usage: $0 [OPTIONS]"
    echo ""
    echo "Options:"
    echo "  --unit-only         Run only unit tests (no integration, lint, format, type)"
    echo "  --integration-only Run only integration tests"
    echo "  --no-lint          Skip flake8 linting"
    echo "  --no-format        Skip black formatting check"
    echo "  --no-type          Skip mypy type checking"
    echo "  --no-coverage      Skip coverage report"
    echo "  --clean            Clean coverage and cache files before running"
    echo "  -h, --help         Show this help message"
    echo ""
    exit 0
fi

if [ "$CLEAN" = true ]; then
    echo "Cleaning coverage and cache files..."
    rm -rf .coverage htmlcov .pytest_cache
    rm -rf tests/.coverage tests/htmlcov tests/.pytest_cache
    find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
    find . -type d -name ".mypy_cache" -exec rm -rf {} + 2>/dev/null || true
    find . -type d -name ".pytest_cache" -exec rm -rf {} + 2>/dev/null || true
    echo "Clean complete."
    echo ""
fi

COVERAGE_FLAGS="--cov=. --cov-report=term-missing"
if [ "$RUN_COVERAGE" = false ]; then
    COVERAGE_FLAGS=""
fi

if [ "$RUN_LINT" = true ]; then
    echo "=========================================="
    echo "Running flake8 linting..."
    echo "=========================================="
    flake8 . --count --select=E9,F63,F7,F82 --show-source --statistics || true
    echo ""
fi

if [ "$RUN_FORMAT" = true ]; then
    echo "=========================================="
    echo "Checking code formatting (black)..."
    echo "=========================================="
    black --check . || true
    echo ""
fi

if [ "$RUN_TYPE" = true ]; then
    echo "=========================================="
    echo "Running type checks (mypy)..."
    echo "=========================================="
    mypy . || true
    echo ""
fi

TEST_DIRS=""
if [ "$RUN_UNIT" = true ]; then
    TEST_DIRS="$TEST_DIRS tests/unit"
fi

if [ "$RUN_INTEGRATION" = true ]; then
    TEST_DIRS="$TEST_DIRS tests/integration"
fi

if [ -n "$TEST_DIRS" ]; then
    echo "=========================================="
    echo "Running pytest..."
    echo "=========================================="
    pytest $TEST_DIRS -v $COVERAGE_FLAGS
    echo ""
fi

echo "=========================================="
echo "Test run complete!"
echo "=========================================="
echo ""
echo "Coverage reports:"
if [ -f "htmlcov/index.html" ]; then
    echo "  - HTML: htmlcov/index.html"
fi
if [ -f "coverage.xml" ]; then
    echo "  - XML:  coverage.xml"
fi
