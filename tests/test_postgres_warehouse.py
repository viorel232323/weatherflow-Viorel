"""Tests for Docker/PostgreSQL warehouse assets that do not require a running container."""
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import yaml

import weatherflow.load as load_module
from run_sql import split_statements
from weatherflow.load import (UPSERT_FACT_POSTGRES_SQL, load, to_postgres_value,
                              to_postgres_rows)
from weatherflow.transform import transform

ROOT = Path(__file__).resolve().parents[1]


def test_compose_uses_postgres_18_named_volume_and_health_check():
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    warehouse = compose["services"]["warehouse"]
    assert warehouse["image"] == "postgres:18"
    assert warehouse["ports"] == ["5433:5432"]
    assert "pgdata:/var/lib/postgresql" in warehouse["volumes"]
    assert "pg_isready -U $${POSTGRES_USER} -d $${POSTGRES_DB}" in warehouse["healthcheck"]["test"][1]
    assert compose["volumes"] == {"pgdata": None}


def test_postgres_schema_has_warehouse_constraints_and_types():
    schema = (ROOT / "sql" / "schema_postgres.sql").read_text(encoding="utf-8")
    assert "INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY" in schema
    assert "TIMESTAMPTZ NOT NULL" in schema
    assert "BOOLEAN NOT NULL" in schema
    assert "DOUBLE PRECISION" in schema
    assert "REFERENCES dim_city (city_id)" in schema
    assert "outdoor_work_risk IN ('low', 'medium', 'high')" in schema


def test_postgres_upsert_reports_whether_a_fact_was_inserted():
    assert "ON CONFLICT (city_id, observed_at_utc, source) DO UPDATE" in UPSERT_FACT_POSTGRES_SQL
    assert "RETURNING (xmax = 0) AS inserted" in UPSERT_FACT_POSTGRES_SQL
    assert "%s" in UPSERT_FACT_POSTGRES_SQL


def test_postgres_adaptation_keeps_boolean_and_timezone_aware_timestamp_types():
    timestamp = pd.Timestamp(datetime(2026, 11, 23, 9, tzinfo=timezone.utc))
    converted = to_postgres_rows(pd.DataFrame({"when": [timestamp], "daylight": [True]}))[0]
    assert converted == (timestamp.to_pydatetime(), True)
    assert type(converted[1]) is bool
    assert to_postgres_value(pd.NA) is None


def test_loader_selects_postgres_when_database_url_is_set(monkeypatch, test_config, payload_factory, codes):
    raw = [(city["name"], payload_factory()) for city in test_config["cities"]]
    frame = transform(raw, codes, source="open_meteo_forecast")
    received = []
    monkeypatch.setenv("DATABASE_URL", "postgresql://test:fake@localhost:5433/test")
    monkeypatch.setattr(load_module, "load_postgres",
                        lambda df, config, url: received.append((len(df), url)) or len(df))

    assert load(frame, test_config) == 240
    assert received == [(240, "postgresql://test:fake@localhost:5433/test")]


def test_analysis_sql_is_postgresql_compatible():
    sql = (ROOT / "sql" / "analysis_queries.sql").read_text(encoding="utf-8")
    assert "date('now'" not in sql
    assert "CURRENT_DATE - INTERVAL '1 day'" in sql
    assert "COUNT(DISTINCT (f.city_id, f.observed_at_utc, f.source))" in sql
    assert "COUNT(*) FILTER" in sql
    assert "ROUND(AVG(f.temperature_c)::NUMERIC, 1)" in sql
    assert len(split_statements(sql)) == 6
