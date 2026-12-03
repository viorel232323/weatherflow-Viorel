-- WeatherFlow PostgreSQL star schema.
-- Grain of fact_weather_hourly: one row per city, per hour, per source.

CREATE TABLE IF NOT EXISTS dim_city (
    city_id    INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    city_name  TEXT    NOT NULL UNIQUE,
    country    TEXT    NOT NULL,
    latitude   DOUBLE PRECISION NOT NULL,
    longitude  DOUBLE PRECISION NOT NULL
);

CREATE TABLE IF NOT EXISTS dim_date (
    date_id     INTEGER PRIMARY KEY,
    full_date   DATE    NOT NULL UNIQUE,
    year        INTEGER NOT NULL,
    month       INTEGER NOT NULL CHECK (month BETWEEN 1 AND 12),
    month_name  TEXT    NOT NULL,
    day         INTEGER NOT NULL CHECK (day BETWEEN 1 AND 31),
    day_of_week INTEGER NOT NULL CHECK (day_of_week BETWEEN 1 AND 7),
    day_name    TEXT    NOT NULL,
    is_weekend  BOOLEAN NOT NULL
);

CREATE TABLE IF NOT EXISTS fact_weather_hourly (
    city_id             INTEGER NOT NULL REFERENCES dim_city (city_id),
    date_id             INTEGER NOT NULL REFERENCES dim_date (date_id),
    observed_at_utc     TIMESTAMPTZ NOT NULL,
    observed_at_local   TIMESTAMPTZ NOT NULL,
    hour_local          INTEGER NOT NULL CHECK (hour_local BETWEEN 0 AND 23),
    temperature_c       DOUBLE PRECISION,
    feels_like_c        DOUBLE PRECISION,
    temperature_f       DOUBLE PRECISION,
    humidity_pct        INTEGER,
    precipitation_mm    DOUBLE PRECISION,
    wind_speed_kmh      DOUBLE PRECISION,
    wind_speed_ms       DOUBLE PRECISION,
    beaufort_scale      INTEGER CHECK (beaufort_scale BETWEEN 0 AND 12),
    weather_code        INTEGER,
    weather_description TEXT,
    weather_category    TEXT,
    is_daylight         BOOLEAN NOT NULL,
    outdoor_work_risk   TEXT NOT NULL CHECK (outdoor_work_risk IN ('low', 'medium', 'high')),
    source              TEXT NOT NULL,
    ingested_at_utc     TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (city_id, observed_at_utc, source)
);
