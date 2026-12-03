"""Task 3.3: checks on the Docker files (they run without Docker installed)."""
import importlib
from pathlib import Path

import yaml

import weatherflow.config as config_module

ROOT = Path(__file__).resolve().parents[1]


def test_dockerfile_is_slim_non_root_and_runs_the_cli():
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert dockerfile.startswith("# WeatherFlow") and "FROM python:3.12-slim" in dockerfile
    assert dockerfile.index("pip install --no-cache-dir -r requirements.txt") < dockerfile.index("COPY src/ src/")
    assert "USER weatherflow" in dockerfile
    assert 'ENTRYPOINT ["python", "-m", "weatherflow"]' in dockerfile
    assert 'CMD ["run"]' in dockerfile


def test_dockerignore_keeps_secrets_and_data_out_of_the_image():
    ignored = (ROOT / ".dockerignore").read_text(encoding="utf-8").split()
    for pattern in [".env", ".venv/", "data/", ".git/", "__pycache__/", "*.db", ".pytest_cache/"]:
        assert pattern in ignored


def test_pipeline_service_talks_to_the_warehouse_by_service_name():
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    pipeline = compose["services"]["pipeline"]
    assert pipeline["build"] == "."
    assert pipeline["env_file"] == [".env"]
    assert "@warehouse:5432/" in pipeline["environment"]["DATABASE_URL"]
    assert pipeline["depends_on"] == {"warehouse": {"condition": "service_healthy"}}
    assert "./data:/app/data" in pipeline["volumes"]


def test_weatherflow_config_variable_points_at_another_config_file(monkeypatch, tmp_path):
    monkeypatch.setenv("WEATHERFLOW_CONFIG", str(tmp_path / "config.yaml"))
    assert importlib.reload(config_module).CONFIG_FILE == tmp_path / "config.yaml"
    monkeypatch.delenv("WEATHERFLOW_CONFIG")
    assert importlib.reload(config_module).CONFIG_FILE == ROOT / "config.yaml"
