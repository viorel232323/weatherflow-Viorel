"""Load: write the star schema (dim_city, dim_date, fact_weather_hourly) into PostgreSQL.

When DATABASE_URL is configured, dimensions and facts are written in one psycopg
transaction. Facts are upserted on (city_id, observed_at_utc, source), so re-runs
update rows instead of duplicating them. SQLite remains only for legacy unit tests.
"""
import logging
import os
import sqlite3
from contextlib import closing
from datetime import date, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)
PROJECT_ROOT = Path(__file__).resolve().parents[2]
POSTGRES_SCHEMA_FILE = PROJECT_ROOT / "sql" / "schema_postgres.sql"

FACT_COLUMNS = [
    "city_id", "date_id", "observed_at_utc", "observed_at_local", "hour_local",
    "temperature_c", "feels_like_c", "temperature_f", "humidity_pct", "precipitation_mm",
    "wind_speed_kmh", "wind_speed_ms", "beaufort_scale", "weather_code",
    "weather_description", "weather_category", "is_daylight", "outdoor_work_risk",
    "source", "ingested_at_utc",
]
FACT_KEY = ["city_id", "observed_at_utc", "source"]

UPSERT_FACT_SQL = (
    f"INSERT INTO fact_weather_hourly ({', '.join(FACT_COLUMNS)}) "
    f"VALUES ({', '.join('?' for _ in FACT_COLUMNS)}) "
    f"ON CONFLICT ({', '.join(FACT_KEY)}) DO UPDATE SET "
    + ", ".join(f"{column} = excluded.{column}" for column in FACT_COLUMNS if column not in FACT_KEY)
)
UPSERT_FACT_POSTGRES_SQL = (
    f"INSERT INTO fact_weather_hourly ({', '.join(FACT_COLUMNS)}) "
    f"VALUES ({', '.join('%s' for _ in FACT_COLUMNS)}) "
    f"ON CONFLICT ({', '.join(FACT_KEY)}) DO UPDATE SET "
    + ", ".join(f"{column} = EXCLUDED.{column}" for column in FACT_COLUMNS if column not in FACT_KEY)
    + " RETURNING (xmax = 0) AS inserted"
)
UPSERT_CITY_SQL = """
    INSERT INTO dim_city (city_name, country, latitude, longitude) VALUES (?, ?, ?, ?)
    ON CONFLICT (city_name) DO UPDATE SET
        country = excluded.country, latitude = excluded.latitude, longitude = excluded.longitude
"""
INSERT_DATE_SQL = """
    INSERT INTO dim_date (date_id, full_date, year, month, month_name, day, day_of_week, day_name, is_weekend)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT (date_id) DO NOTHING
"""
UPSERT_CITY_POSTGRES_SQL = """
    INSERT INTO dim_city (city_name, country, latitude, longitude) VALUES (%s, %s, %s, %s)
    ON CONFLICT (city_name) DO UPDATE SET
        country = EXCLUDED.country, latitude = EXCLUDED.latitude, longitude = EXCLUDED.longitude
"""
INSERT_DATE_POSTGRES_SQL = """
    INSERT INTO dim_date (date_id, full_date, year, month, month_name, day, day_of_week, day_name, is_weekend)
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
    ON CONFLICT (date_id) DO NOTHING
"""

COUNT_FACTS_SQL = "SELECT COUNT(*) FROM fact_weather_hourly"
WATERMARK_SQL = """
    SELECT MAX(f.observed_at_utc)
    FROM fact_weather_hourly AS f
    JOIN dim_city AS c ON c.city_id = f.city_id
    WHERE c.city_name = ? AND f.source = ? AND f.observed_at_utc <= ?
"""
WATERMARK_POSTGRES_SQL = """
    SELECT MAX(f.observed_at_utc)
    FROM fact_weather_hourly AS f
    JOIN dim_city AS c ON c.city_id = f.city_id
    WHERE c.city_name = %s AND f.source = %s AND f.observed_at_utc <= %s
"""


def database_url() -> str | None:
    """Return the PostgreSQL connection string from the environment, if configured."""
    return os.getenv("DATABASE_URL") or None


def connect_postgres(url: str):
    """Open a psycopg 3 connection without logging the credential-bearing URL."""
    try:
        import psycopg
    except ImportError as error:
        raise RuntimeError("PostgreSQL loading needs psycopg[binary]; install requirements.txt.") from error
    return psycopg.connect(url, autocommit=True)


def to_sql_value(value: Any) -> Any:
    """Convert a pandas/numpy value to a plain Python value that SQLite can store."""
    if value is None or value is pd.NA or (isinstance(value, float) and np.isnan(value)):
        return None
    if isinstance(value, pd.Timestamp):
        return value.isoformat()  # e.g. 2026-11-22T00:00:00+00:00
    if isinstance(value, (bool, np.bool_)):
        return int(value)
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.floating):
        return float(value)
    return value


def to_rows(df: pd.DataFrame) -> list[tuple]:
    """Turn every DataFrame row into a tuple of plain Python values."""
    return [tuple(to_sql_value(v) for v in row) for row in df.itertuples(index=False, name=None)]


def to_postgres_value(value: Any) -> Any:
    """Convert pandas/numpy values to types psycopg can adapt, preserving booleans and timestamps."""
    if value is None or value is pd.NA or (isinstance(value, float) and np.isnan(value)):
        return None
    if isinstance(value, pd.Timestamp):
        return value.to_pydatetime()
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.floating):
        return float(value)
    return value


def to_postgres_rows(df: pd.DataFrame) -> list[tuple]:
    """Turn every DataFrame row into a psycopg-compatible tuple."""
    return [tuple(to_postgres_value(value) for value in row)
            for row in df.itertuples(index=False, name=None)]


def build_dim_date(start: date, end: date) -> pd.DataFrame:
    """One row per calendar day from start to end, inclusive."""
    days = pd.date_range(start, end, freq="D")
    return pd.DataFrame({
        "date_id": days.strftime("%Y%m%d").astype(int),
        "full_date": days.strftime("%Y-%m-%d"),
        "year": days.year,
        "month": days.month,
        "month_name": days.strftime("%B"),
        "day": days.day,
        "day_of_week": days.day_of_week + 1,  # pandas counts Monday as 0
        "day_name": days.strftime("%A"),
        "is_weekend": days.day_of_week >= 5,
    })


def build_fact_rows(df: pd.DataFrame, city_ids: dict[str, int]) -> list[tuple]:
    """Add city_id, date_id (the London date) and hour_local, and return the fact rows."""
    facts = df.copy()
    facts["city_id"] = facts["city"].map(city_ids)
    facts["date_id"] = facts["observed_at_local"].dt.strftime("%Y%m%d").astype(int)
    facts["hour_local"] = facts["observed_at_local"].dt.hour
    return to_rows(facts[FACT_COLUMNS])


def build_postgres_fact_rows(df: pd.DataFrame, city_ids: dict[str, int]) -> list[tuple]:
    """Add fact-table keys and return PostgreSQL-compatible values."""
    facts = df.copy()
    facts["city_id"] = facts["city"].map(city_ids)
    facts["date_id"] = facts["observed_at_local"].dt.strftime("%Y%m%d").astype(int)
    facts["hour_local"] = facts["observed_at_local"].dt.hour
    return to_postgres_rows(facts[FACT_COLUMNS])


def apply_schema(conn: sqlite3.Connection, schema_file: Path) -> None:
    """Create the tables if they don't exist yet."""
    conn.executescript(schema_file.read_text(encoding="utf-8"))


def apply_postgres_schema(conn, schema_file: Path = POSTGRES_SCHEMA_FILE) -> None:
    """Create PostgreSQL tables one statement at a time inside the caller's transaction."""
    for statement in schema_file.read_text(encoding="utf-8").split(";"):
        if statement.strip():
            conn.execute(statement)


def load_sqlite(df: pd.DataFrame, config: dict[str, Any]) -> int:
    """Upsert cities, dates and facts in one transaction. Return the number of fact rows written."""
    db_path = config["paths"]["database"]
    db_path.parent.mkdir(parents=True, exist_ok=True)
    dim_date = build_dim_date(config["dim_date"]["start"], config["dim_date"]["end"])
    cities = [(c["name"], c["country"], c["latitude"], c["longitude"]) for c in config["cities"]]

    with closing(sqlite3.connect(db_path)) as conn:
        conn.execute("PRAGMA foreign_keys = ON")  # SQLite only checks foreign keys when asked
        apply_schema(conn, config["paths"]["schema"])
        with conn:  # one transaction: dimensions and facts are all saved, or none are
            conn.executemany(UPSERT_CITY_SQL, cities)
            conn.executemany(INSERT_DATE_SQL, to_rows(dim_date))
            city_ids = dict(conn.execute("SELECT city_name, city_id FROM dim_city").fetchall())
            rows = build_fact_rows(df, city_ids)
            before = conn.execute(COUNT_FACTS_SQL).fetchone()[0]
            conn.executemany(UPSERT_FACT_SQL, rows)
            new = conn.execute(COUNT_FACTS_SQL).fetchone()[0] - before
    logger.info("Loaded %d fact rows into %s: %d new, %d updated", len(rows), db_path.name, new, len(rows) - new)
    return len(rows)


def load_postgres(df: pd.DataFrame, config: dict[str, Any], url: str) -> int:
    """Upsert dimensions and facts into PostgreSQL in one transaction."""
    dim_date = build_dim_date(config["dim_date"]["start"], config["dim_date"]["end"])
    cities = [(city["name"], city["country"], city["latitude"], city["longitude"])
              for city in config["cities"]]

    with connect_postgres(url) as conn:
        with conn.transaction():
            apply_postgres_schema(conn, config["paths"].get("schema_postgres", POSTGRES_SCHEMA_FILE))
            with conn.cursor() as cur:
                cur.executemany(UPSERT_CITY_POSTGRES_SQL, cities)
                cur.executemany(INSERT_DATE_POSTGRES_SQL, to_postgres_rows(dim_date))
                city_ids = dict(cur.execute("SELECT city_name, city_id FROM dim_city").fetchall())
                rows = build_postgres_fact_rows(df, city_ids)
                inserted = 0
                for row in rows:
                    inserted += bool(cur.execute(UPSERT_FACT_POSTGRES_SQL, row).fetchone()[0])

    updated = len(rows) - inserted
    logger.info("Loaded %d fact rows into PostgreSQL: %d new, %d updated", len(rows), inserted, updated)
    return len(rows)


def load(df: pd.DataFrame, config: dict[str, Any]) -> int:
    """Load to PostgreSQL when DATABASE_URL is set; use SQLite only for legacy local tests."""
    url = database_url()
    return load_postgres(df, config, url) if url else load_sqlite(df, config)


def count_rows(db_path: Path) -> int:
    """Total rows in fact_weather_hourly, used to prove that re-runs add no duplicates."""
    url = database_url()
    if url:
        with connect_postgres(url) as conn:
            return conn.execute(COUNT_FACTS_SQL).fetchone()[0]
    with closing(sqlite3.connect(db_path)) as conn:
        return conn.execute("SELECT COUNT(*) FROM fact_weather_hourly").fetchone()[0]


def read_watermark(db_path: Path, city_name: str, source: str, now: datetime) -> datetime | None:
    """The latest hour already loaded for this city and source, counting only hours up to now.

    Forecast hours after now are ignored, so the next run fetches and refreshes them.
    Returns None if nothing is loaded yet.
    """
    url = database_url()
    if url:
        with connect_postgres(url) as conn:
            return conn.execute(WATERMARK_POSTGRES_SQL, (city_name, source, now)).fetchone()[0]
    if not db_path.exists():
        return None
    with closing(sqlite3.connect(db_path)) as conn:
        latest = conn.execute(WATERMARK_SQL, (city_name, source, now.isoformat(timespec="seconds"))).fetchone()[0]
    return datetime.fromisoformat(latest) if latest else None


def write_parquet(df: pd.DataFrame, processed_dir: Path, run_time: datetime, tag: str = "") -> Path:
    """Save df as processed_dir/weather_hourly/run_date=<YYYY-MM-DD>/part-<timestamp>.parquet."""
    folder = processed_dir / "weather_hourly" / f"run_date={run_time:%Y-%m-%d}"
    folder.mkdir(parents=True, exist_ok=True)
    suffix = f"_{tag}" if tag else ""
    path = folder / f"part-{run_time:%Y%m%dT%H%M%S}{suffix}.parquet"
    df.to_parquet(path, index=False)
    logger.info("Wrote %d rows to %s", len(df), path.relative_to(processed_dir))
    return path
