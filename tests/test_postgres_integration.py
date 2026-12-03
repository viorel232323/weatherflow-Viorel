"""Task 3.2 against a REAL PostgreSQL: three loads give the same count, a failed load saves nothing.

Skipped unless TEST_DATABASE_URL is set. It works in its own schema, which is
dropped at the end, so your warehouse tables are never touched. Run it with:
    $env:TEST_DATABASE_URL = "postgresql://<user>:<password>@localhost:5433/<db>"
    python -m pytest tests/test_postgres_integration.py -v
"""
import os
from datetime import datetime, timezone

import pytest

from weatherflow.load import connect_postgres, count_rows, load, read_watermark
from weatherflow.transform import transform

TEST_URL = os.getenv("TEST_DATABASE_URL")
SCHEMA = "weatherflow_test"
NOW = datetime(2026, 11, 23, 10, 30, tzinfo=timezone.utc)

pytestmark = pytest.mark.skipif(not TEST_URL, reason="set TEST_DATABASE_URL to run against PostgreSQL")


@pytest.fixture
def postgres(monkeypatch):
    """Point the loader at a throw-away schema in the test database."""
    with connect_postgres(TEST_URL) as conn:
        conn.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
        conn.execute(f"CREATE SCHEMA {SCHEMA}")
    separator = "&" if "?" in TEST_URL else "?"
    monkeypatch.setenv("DATABASE_URL", f"{TEST_URL}{separator}options=-csearch_path%3D{SCHEMA}")
    yield
    with connect_postgres(TEST_URL) as conn:
        conn.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")


@pytest.fixture
def weather_df(test_config, codes, payload_factory):
    raw = [(city["name"], payload_factory()) for city in test_config["cities"]]
    return transform(raw, codes, NOW, "open_meteo_forecast")


def test_three_loads_give_the_same_row_count(postgres, weather_df, test_config, caplog):
    with caplog.at_level("INFO"):
        counts = [load(weather_df, test_config) and count_rows(test_config["paths"]["database"]) for _ in range(3)]
    assert counts == [240, 240, 240]
    assert "240 new, 0 updated" in caplog.text and "0 new, 240 updated" in caplog.text


def test_failed_load_leaves_no_new_rows(postgres, weather_df, test_config):
    load(weather_df, test_config)
    bad = weather_df.copy()
    bad["temperature_c"] = 99.0
    bad.loc[120, "outdoor_work_risk"] = "extreme"          # breaks the CHECK constraint mid-load
    with pytest.raises(Exception, match="check constraint"):
        load(bad, test_config)
    assert count_rows(test_config["paths"]["database"]) == 240
    with connect_postgres(os.environ["DATABASE_URL"]) as conn:
        assert conn.execute("SELECT COUNT(*) FROM fact_weather_hourly WHERE temperature_c = 99").fetchone()[0] == 0


def test_watermark_comes_from_postgres(postgres, weather_df, test_config):
    load(weather_df, test_config)
    mark = read_watermark(test_config["paths"]["database"], "London", "open_meteo_forecast", NOW)
    assert mark == datetime(2026, 11, 23, 10, tzinfo=timezone.utc)
