# WeatherFlow: hourly weather pipeline for five UK cities

Viorel Grozea  LSA Data Engineering Internship, November 2026

## Goal

A regional events company plans outdoor work in five UK cities: London, Manchester,
Birmingham, Edinburgh and Cardiff. Its planners need hourly weather they can trust,
refreshed automatically, with a dashboard that flags risky conditions. This project
builds that pipeline step by step. One command pulls live weather for the
five cities from two forecast providers, saves the raw responses unchanged, cleans
them, and loads them into a PostgreSQL warehouse running in Docker that can be queried with SQL.

## Install the dependencies and the package:

   ```sh
   pip install -r requirements-dev.txt
   pip install -e .        # required: makes the src/ package importable
   ```

## Set up the WeatherAPI secret

WeatherAPI needs a personal API key. Create the ignored `.env` file from the committed template,
then replace its placeholder value with the key from your WeatherAPI dashboard:

```powershell
Copy-Item .env.example .env
```

`WEATHERAPI_KEY` is read with `python-dotenv`; it is never stored in `config.yaml`, raw data,
Parquet, PostgreSQL, or pipeline logs. A WeatherAPI or all-source run stops with exit code `1` before
making a request if the key is missing.

The same `.env` file configures the local PostgreSQL warehouse. Replace the fake
`POSTGRES_PASSWORD` and use the identical password inside `DATABASE_URL`; do not commit `.env`.

## Start the PostgreSQL warehouse

With Docker Desktop running, start and confirm the healthy PostgreSQL 18 service:

```powershell
docker compose up -d warehouse
docker compose ps
```

It listens on `localhost:5433`, initializes `sql/schema_postgres.sql`, and stores its data in the
named `pgdata` volume. `docker compose down` stops the service without deleting its rows; only
`docker compose down -v` deliberately removes the volume. The pipeline reads `DATABASE_URL` from
the environment and writes each load to PostgreSQL in one transaction.

## Run everything with Docker

The pipeline also runs as a container, so it needs no Python or virtual environment on the
machine, only Docker. Secrets still come from `.env` at run time; they are never copied into the image
(`.dockerignore` excludes `.env`, `data/`, `.venv/` and `.git/`).

```powershell
Copy-Item .env.example .env                          # then put in your own key and password
docker compose up -d warehouse                       # PostgreSQL 18, wait for "healthy"
docker compose build pipeline                        # build the image (python:3.12-slim, non-root user)
docker compose run --rm pipeline backfill --days 7   # history from the archive API
docker compose run --rm pipeline run                 # both sources; prints the row counts
docker compose run --rm pipeline run                 # again: same row counts (idempotent)
echo $LASTEXITCODE                                   # the container's exit code is the CLI's: 0 or 1
```

- Inside Docker the database host is the service name: `DATABASE_URL` points at `warehouse:5432`,
  not `localhost` (`docker-compose.yml` sets it; your `.env` keeps the laptop URL on port 5433).
- `./data`, `./logs` and `./docs/dq_reports` are mounted, so raw, processed, quarantine files,
  logs and DQ reports land on your machine.
- Missing key: `docker compose run --rm -e WEATHERAPI_KEY= pipeline run --source weatherapi`
  stops before any request and exits with code `1`.
- No secrets in the image: `docker run --rm --entrypoint ls weatherflow-pipeline -a` shows no `.env`.

## How to run the pipeline

With the virtual environment active, from any folder:

```sh
python -m weatherflow run                     # both forecast providers (the default)
python -m weatherflow run --source open_meteo # Open-Meteo only
python -m weatherflow run --source weatherapi # WeatherAPI only
python -m weatherflow backfill --days 30      # history: the 30 days ending 5 days ago
python -m weatherflow backfill --start-date 2026-10-01 --end-date 2026-10-07
```

**`run` (incremental).** For each city it reads a **watermark**: the latest hour already loaded that
has actually happened (`observed_at_utc <= now`, so loaded forecast hours don't count). It then asks the
forecast API for the hours from **2 hours before** the earliest watermark up to 23:00 today, so new hours
are added and the forecast is refreshed. The 2-hour overlap catches late corrections, and the upsert makes
the overlap harmless. With an empty database it falls back to `past_days: 1` (yesterday 00:00 onwards).

**`backfill` (history).** Uses the Open-Meteo **archive** API, which runs about 5 days behind real time,
so by default it ends 5 days ago. It asks for 7 days per request per city (with a 1 s pause), saves every
chunk unchanged, and loads the rows with `source = open_meteo_archive`.

Both commands use the **same** transform -> validate -> load code. Every response is saved unchanged to
`data/raw/<YYYY-MM-DD>/`, rows go to PostgreSQL, and every step is logged to the screen and to
`logs/pipeline.log`, including the requested hours and how many rows were **new vs updated**.

`run` writes Open-Meteo forecast rows as `open_meteo_forecast` and WeatherAPI rows as
`weatherapi_forecast`, preserving both provider opinions at the `(city, hour, source)` grain.
WeatherAPI's free-plan forecast is incremental only; `backfill` intentionally remains
`open_meteo_archive`. Its condition codes are translated via `src/weatherflow/reference/weatherapi_codes.csv`.
The data-quality reports warn when the providers differ by more than the configurable
`data_quality.max_cross_source_temperature_difference_c` (3 °C by default), including the count and worst city.

**Rebuild history, do not copy a database file.** To populate a fresh warehouse, keep the raw zone and
re-run `python -m weatherflow backfill --days 30` (or reprocess the raw files in a later task). This makes
the PostgreSQL warehouse reproducible and avoids transferring local SQLite state.

- **Settings** (API URLs, cities, paths, retries, overlap, chunk size) live in `config.yaml`, not in the code.
- **Retries:** timeouts and 5xx answers are retried after 1 s, 2 s and 4 s;
  4xx answers are not retried.
- **Data quality:** every city must have every requested hour (`days × 24` for a backfill), or nothing is loaded.
- **Exit code:** `0` on success, `1` if a city or a blocking check fails, so a scheduler can see failures.
- **Re-running is safe:** rows are upserted on `(city, observed_at_utc, source)`, so a re-run updates rows
  instead of adding them.

| Evidence (24 Nov 2026) | Result |
|---|---|
| `backfill --days 30`, run twice | 3,600 rows (30 days × 24 h × 5 cities): 3,600 new, then 0 new and 3,600 updated |
| `run` after the previous day's load | requested 23 Nov 21:00 to 24 Nov 23:00 (27 h per city): 120 new, 15 updated |
| `run` again a minute later | requested 24 Nov 10:00 to 23:00 (14 h per city): 0 new, 70 updated |
| PostgreSQL backfill, 3 runs of 28 Nov 2026 | 120 facts after every run; each repeat logged 0 new and 120 updated |
| PostgreSQL backfill, then rerun 27 Nov 2026 | 240 facts total; first run logged 120 new, then 0 new and 120 updated |
| `docker compose down` then `up -d --wait warehouse` | warehouse returned healthy with 120 persisted facts before the next backfill |

`etl_v1.py` kept for history.

## How to run the tests

```sh
python -m pytest                                        # 122 tests (+3 that need PostgreSQL), about 4 seconds
python -m pytest --cov=src --cov-report=term-missing    # the same, plus coverage
```

The tests never call the real API and never touch `data/`. The API is faked with `monkeypatch`,
and every file and database is written to a temporary folder (`tmp_path`).

| File | What it proves |
|---|---|
| `tests/test_transform.py` | unit conversions, the WMO lookup, Beaufort and outdoor-work-risk boundaries |
| `tests/test_validate.py` | bad rows are quarantined with a reason; duplicates or missing hours block the load |
| `tests/test_extract.py` | 5xx and timeouts are retried after 1 s, 2 s, 4 s; 4xx is not; one failing city doesn't stop the others |
| `tests/test_load.py` | loading twice keeps 240 rows; a failed load saves nothing (one transaction) |
| `tests/test_postgres_warehouse.py` | Docker service, PostgreSQL DDL, upsert semantics and analysis SQL are correct |
| `tests/test_postgres_integration.py` | on a real PostgreSQL (set `TEST_DATABASE_URL`): 3 loads give the same count; a load that fails mid-way leaves no rows |
| `tests/test_docker_assets.py` | the Dockerfile is slim, non-root and runs the CLI; `.dockerignore` keeps `.env` out; the pipeline reaches `warehouse:5432` |
| `tests/test_pipeline.py` | end to end: a good run returns 0 and loads 240 rows; bad data returns 1 and loads nothing |
| `tests/test_config_and_cli.py` | a broken `config.yaml` names the missing key; the command returns the pipeline's exit code | 
| `tests/test_incremental_and_backfill.py` | the watermark ignores future forecast hours; the window starts 2 h earlier; a 30-day backfill loads 3,600 rows twice with no change |

**Coverage:** 91% of `src/weatherflow` with the 122 offline tests; 97% when `TEST_DATABASE_URL` points at the warehouse (125 tests).

## How to query the data

```sh
python run_sql.py                 # runs sql/analysis_queries.sql against DATABASE_URL
```

`run_sql.py` uses `psycopg` and `DATABASE_URL`; all analysis queries use PostgreSQL syntax.

## Project layout

```
weatherflow-viorel/
├── README.md
├── .gitignore
├── docker-compose.yml            PostgreSQL 18 warehouse on localhost:5433
├── requirements.txt
├── extract.py            E: call Open-Meteo, land raw JSON 
├── transform_utils.py    flatten(): nested JSON -> tidy table, shared by the notebook and the ETL
├── etl_v1.py             E -> T -> L into SQLite in one command 
├── run_sql.py            prints the results of a .sql file as tables
├── data/                 raw JSON (created by the pipeline, ignored by Git)
├── sql/schema_postgres.sql PostgreSQL star-schema DDL
├── docs/
│   ├── reference_architecture.md / .png   diagram of the reference project, E/T/L labelled
│   ├── reference_critique.md              component table and critique
│   ├── data_dictionary.md                 every column, units and grain
│   ├── figures/temperature_by_city.png    chart from the exploration notebook
│   └── reflections/week_1.md              weekly reflection
├── notebooks/
│   └── 01_explore.ipynb  profiling of the raw data and 6 findings 
└── sql/
    └── week1_queries.sql 3 commented business queries and a duplicate check
```

## Troubleshooting

- **`CERTIFICATE_VERIFY_FAILED` when calling the API.** Some antivirus tools
  and company proxies. `extract.py` calls
  `truststore.inject_into_ssl()` so Python uses the operating system's certificate store, which
  already trusts that certificate. Verification stays on.
- **The notebook shows an old pandas version.** Start Jupyter from the activated `.venv`
  (`jupyter lab` or `jupyter nbconvert ...`), or pick the `.venv` interpreter in VS Code. The first
  cell prints the Python path and pandas version so you can check.
- **Docker cannot connect.** Start Docker Desktop, wait until its engine is running, then retry
  `docker compose up -d warehouse`.

## Data source and licence

Weather data by [Open-Meteo.com](https://open-meteo.com/), licensed under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
