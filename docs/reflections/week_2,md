## What I built

- Turned the Week 1 scripts into a package, `src/weatherflow/`, run with `python -m weatherflow run`.
  All settings live in `config.yaml` (checked at start, with clear errors), every step is logged to the
  screen and `logs/pipeline.log`, timeouts and 5xx answers are retried with backoff, and the exit code is 0 or 1.
- A transform layer of small pure functions: °F and m/s, the Beaufort scale, a WMO code lookup from a CSV,
  `is_daylight` and an `outdoor_work_risk` rule. The output is also saved as partitioned Parquet.
- A star schema in SQLite (`dim_city`, `dim_date`, `fact_weather_hourly`, grain: city × hour × source),
  loaded with an upsert inside one transaction.
- 9 data quality checks across 5 dimensions. Bad rows are quarantined with a reason, blocking failures stop
  the load, and every run writes a DQ report.
- 99 pytest tests with the API faked, 99% coverage.
- A 30-day backfill from the archive API (3,600 rows) and an incremental `run` driven by a watermark.

## What went well

- Each promise is proved by a test: re-runs don't duplicate (240 rows after 3 runs, 3,600 after 2 backfills),
  a failed load saves nothing (one CHECK violation left 0 rows, even in the dimensions), and a 99 °C reading
  is quarantined with the reason `temperature_in_range`.
- Backfill and incremental runs share one transform -> validate -> load function, so there is one set of rules.
- The log now explains each run by itself: watermarks, requested hours, DQ results, and new vs updated rows.

## What was hard, and how I solved it

1. **Small mistakes that stopped everything:** `config.yaml` saved as `config.yamal`, a missing `schema:`
   line, an edit to `transform.py` that wasn't saved, and an `IndentationError`. Each time, the last line
   of the error named the problem, and the config check now lists exactly which key is missing.
2. **The watermark.** The latest loaded hour can be up to a day in the future, because every run also loads
   forecast hours. Counting only hours up to "now" fixed it, and a test proves it (data to 23:00, watermark
   10:00 at 10:30).
3. **Keeping the completeness check on for incremental runs.** Cities can have different watermarks, so
   all cities request the same window, starting from the earliest watermark. The overlap is simply upserted.
4. **Testing without the internet.** `monkeypatch` replaces `requests.get` and `time.sleep`, so the retry
   tests run instantly and even check the waits (1 s, 2 s, 4 s).
5. **PowerShell quoting.** Nested `\"` quotes break in `python -c`, so I used single quotes inside double
   quotes, or a small `.py` file.

## What surprised me

- Writing tests revealed design facts: a failed city also fails "every city, every hour", so nothing is
  loaded and the final `if failed:` branch never runs. I kept it, because all-or-nothing is the safer choice.
- The archive API runs about 5 days behind, and the forecast API accepts exact `start_hour` / `end_hour`,
  with both ends included.
- pandas 3 already warns that `dayofweek` will be removed. The tests showed the warning before it became an error.

## What I would do differently

- Write tests alongside each task instead of at the end. They would have caught the unsaved edit straight away.
- Start earlier. I finished Week 2 late, so the code review exchange (Part C) did not happen with a partner.

## Next week

- Move the warehouse to PostgreSQL in Docker, containerise the pipeline, and add WeatherAPI as a second
  source with the key kept only in `.env`.