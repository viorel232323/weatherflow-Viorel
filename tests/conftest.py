"""Shared test fixtures: sample API payloads and a config that writes only to a temporary folder."""
import copy
import json
from pathlib import Path

import pandas as pd
import pytest

from weatherflow.config import load_config
from weatherflow.reference import read_wmo_codes
from weatherflow.reference import read_weatherapi_codes

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def isolate_database_url(monkeypatch):
    """Keep legacy unit tests independent of a developer's local PostgreSQL .env file."""
    monkeypatch.delenv("DATABASE_URL", raising=False)


@pytest.fixture
def london_payload() -> dict:
    """A real Open-Meteo response for London, trimmed to 6 hours."""
    path = FIXTURES / "open_meteo_london.json"
    return json.loads(path.read_text(encoding="utf-8"))  


@pytest.fixture
def codes() -> pd.DataFrame:
    """The WMO weather-code lookup table."""
    return read_wmo_codes()


@pytest.fixture
def weatherapi_codes() -> pd.DataFrame:
    """The committed WeatherAPI code lookup."""
    return read_weatherapi_codes()


@pytest.fixture
def weatherapi_london_payload() -> dict:
    """A key-free, six-hour WeatherAPI response fixture for London."""
    path = FIXTURES / "weatherapi_london.json"
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture
def test_config(tmp_path: Path) -> dict:
    """The real config, with every output path moved into a temporary folder."""
    config = copy.deepcopy(load_config())
    for key in ["raw_dir", "processed_dir", "quarantine_dir", "dq_report_dir"]:
        config["paths"][key] = tmp_path / key
    config["paths"]["database"] = tmp_path / "test.db"
    config["paths"]["log_file"] = tmp_path / "test.log"
    return config


def make_payload(hours: int = 48, start: str = "2026-11-22T00:00") -> dict:
    """A made-up Open-Meteo payload with `hours` calm, dry hours (for end-to-end tests)."""
    times = pd.date_range(start, periods=hours, freq="h").strftime("%Y-%m-%dT%H:%M").tolist()
    return {
        "latitude": 51.5,
        "longitude": -0.12,
        "hourly": {
            "time": times,
            "temperature_2m": [10.0] * hours,
            "relative_humidity_2m": [80] * hours,
            "apparent_temperature": [9.0] * hours,
            "precipitation": [0.0] * hours,
            "wind_speed_10m": [10.0] * hours,
            "weather_code": [3] * hours,
            "is_day": [1] * hours,
        },
    }


def make_weatherapi_payload(hours: int = 24, start: str = "2026-11-23T00:00") -> dict:
    """A minimal WeatherAPI-shaped payload for pipeline tests, with no secret in it."""
    times = pd.date_range(start, periods=hours, freq="h", tz="UTC")
    return {
        "location": {"name": "Test city", "tz_id": "Europe/London"},
        "forecast": {"forecastday": [{
            "date": times[0].strftime("%Y-%m-%d"),
            "hour": [{
                "time_epoch": int(timestamp.timestamp()),
                "time": timestamp.strftime("%Y-%m-%d %H:%M"),
                "temp_c": 11.0,
                "feelslike_c": 10.0,
                "humidity": 80,
                "precip_mm": 0.0,
                "wind_kph": 10.0,
                "is_day": 1,
                "condition": {"code": 1003},
            } for timestamp in times],
        }]},
    }


@pytest.fixture
def payload_factory():
    """Gives tests the make_payload function, to build payloads of any length."""
    return make_payload


@pytest.fixture
def weatherapi_payload_factory():
    """Gives tests a factory for WeatherAPI-shaped payloads."""
    return make_weatherapi_payload
