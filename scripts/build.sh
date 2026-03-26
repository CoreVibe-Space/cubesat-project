#!/bin/bash
set -e

echo "Building CubeSat project..."

echo "Installing dependencies..."
pip install -r requirements.txt -q
pip install -r requirements-dev.txt -q

echo "Building HIL module..."
cd ground-station/hil/cubesat-hil
pip install -e . -q 2>/dev/null || true

echo "Building Simulation module..."
cd ../../simulation/cubesat-sim
pip install -e . -q 2>/dev/null || true

echo "Building Flight Software..."
cd ../../../flight-software/cubesat-obc
if command -v cmake &> /dev/null; then
    mkdir -p build
    cd build
    cmake ..
    make -j$(nproc)
else
    echo "CMake not found, skipping OBC build"
fi

echo "Build complete!"
