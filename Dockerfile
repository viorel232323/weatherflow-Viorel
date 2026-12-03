# WeatherFlow pipeline image.
#   docker compose build pipeline
#   docker compose run --rm pipeline run            (default command)
#   docker compose run --rm pipeline backfill --days 7
FROM python:3.12-slim

# No .pyc files; log lines appear immediately; config.yaml lives in /app.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    WEATHERFLOW_CONFIG=/app/config.yaml

WORKDIR /app

# 1. Dependencies first: this layer is cached until requirements.txt changes.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 2. Then the package itself, and the files it reads at run time.
COPY pyproject.toml .
COPY src/ src/
RUN pip install --no-cache-dir --no-deps .
COPY config.yaml .
COPY sql/ sql/

# 3. Run as a normal (non-root) user who owns the folders the pipeline writes to.
RUN useradd --create-home --uid 1000 weatherflow \
    && mkdir -p data logs docs/dq_reports \
    && chown -R weatherflow:weatherflow /app
USER weatherflow

# The container exit code is the CLI exit code: 0 = success, 1 = failure.
ENTRYPOINT ["python", "-m", "weatherflow"]
CMD ["run"]
