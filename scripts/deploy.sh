#!/bin/bash
set -e

echo "Deploying CubeSat project..."

# Build Docker image
echo "Building Docker image..."
docker build -t cubesat-project:latest .

# Run deployment checks
echo "Running deployment checks..."
docker run --rm cubesat-project:latest python -c "import cubesat_hil; import hil_simulator; print('Modules OK')"

echo "Deployment complete!"
echo "To run the application:"
echo "  docker run -it cubesat-project:latest bash"
