FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-dev.txt

COPY . .

# Default command just runs tests and lint (override as needed)
CMD ["bash", "-lc", "PYTHONPATH=/app pytest --maxfail=1 --disable-warnings -q --cov=./ && flake8 . && black --check . && mypy ."]
