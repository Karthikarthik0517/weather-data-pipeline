# Weather Data Pipeline System

An end-to-end data-engineering project: **extract** weather from the OpenWeatherMap API, **transform** and
**validate** it, **load** it into a normalized SQLite database, then run scheduled collection, historical
analysis, alerts, reports and health monitoring.

Implements **Option 2 – Standard Version** (at least 10 cities, scheduled collection) plus the alerting and basic
monitoring of Option 3. Only runtime dependency: `requests`.

## What we built
- Live weather collection from OpenWeatherMap for 98 Indian cities (state and union territory capitals plus major cities), with retries and rate limiting.
- Validation that rejects impossible values and skips duplicate readings.
- A SQLite database with 7 linked tables.
- Real daily history for 1990-2022 (about 71,000 records, 7 cities; Rourkela covers 2021-2022 only).
- Scheduled collection, weather alerts, daily reports, health checks and logging.
- A Streamlit dashboard and 57 automated tests.

One collection of all 98 cities takes about 2 minutes on the free API plan. Edit `config/cities.json` to change the list.

## Goals
| Requirement | Where |
|---|---|
| SQLite, 3+ normalized tables | `database/schema.sql` (7 tables, 3NF) |
| OpenWeatherMap API client, retries, rate limiting | `src/api_client.py` |
| ETL with error handling + logging | `src/etl_pipeline.py`, `src/config.py` (logging) |
| Validation / quality checks | `src/validators.py` |
| Scheduling | `src/scheduler.py`, `scripts/register_windows_task.ps1`, `scripts/crontab.example` |
| Historical analysis queries | `src/analytics.py` |
| Reports and alerts | `src/reporter.py`, `config/thresholds.json` |
| Monitoring / health checks | `src/monitor.py` |

## Setup
```powershell
# Windows
.\scripts\setup.ps1              # venv, dependencies, DB, tests
```
```bash
# Linux / macOS / Git Bash
bash scripts/setup.sh
```
Manual equivalent: `python -m venv .venv`, activate it, `pip install -r requirements.txt`.

**API key** – create a free key at <https://openweathermap.org/api>, then put it in `.env`
(copied from `config/settings.example.env`): `OPENWEATHER_API_KEY=...`. The key is read from the
environment only and `.env` is git-ignored. New keys can take up to a couple of hours to activate.

**No key?** Add `--mock` to any collecting command. The mock client produces deterministic synthetic
weather (seasons, day/night cycle, monsoon rain) in the exact OpenWeatherMap JSON shape, so the whole
pipeline runs unchanged.

## Usage
All commands: `python -m src.main <command> [options]`

| Command | What it does |
|---|---|
| `init` | Create the database and tables |
| `run [--mock]` | One collection cycle for all cities, then write a report |
| `schedule [--mock] [--interval 60]` | Collect every N minutes until Ctrl+C |
| `backfill [--days 365] [--anomaly-rate 0.005]` | Load synthetic history (demo data, includes some bad records) |
| `analyze` | Answer the five analysis questions |
| `report` | Write `reports/daily_report_<date>.md` |
| `status` | Text dashboard |
| `health` | Health checks; exit code 0 = OK, 1 = WARN, 2 = FAIL (cron/uptime friendly) |
| `backup` | Online backup into `database/backups/` |

Quick demo without an API key:
```bash
python -m src.main backfill --days 30 --anomaly-rate 0.005   # synthetic hourly readings, 98 cities, 30 days
python -m src.main run --mock
python -m src.main status
python -m src.main analyze
```

## Historical data (real, 1990-2022)
`dataset/Temperature_And_Precipitation_Cities_IN/` holds daily station data (tavg/tmin/tmax/precip) for
Bangalore, Chennai, Delhi, Lucknow, Mumbai, Bhubaneswar and Rourkela. Load and analyze it with:
```bash
python -m src.main import-history --replace    # -> daily_weather table (~71k days)
python -m src.main analyze-history
```
Issues found in the supplied files, and how they are handled (details in `config/historical_sources.json`):
- `Rajasthan_..._Jodhpur.csv` is byte-identical to the Bangalore file, so it is **skipped**.
- In the geolocation file the Bangalore and Rajastan rows are swapped; corrected coordinates are used.
- ~40-50% of precipitation values are blank: stored as NULL, never as 0.
- Rows with no temperature at all are rejected (~420); impossible tmin/tmax (e.g. Delhi tmin 0.1 °C in June) are set to NULL and logged; rainfall of 300 mm+ is kept but flagged.
- The data has no humidity, so "humidity vs rainfall" and "peak hour" can only be answered from the synthetic hourly data.

## Streamlit dashboard
```bash
.venv\Scripts\python -m streamlit run dashboard.py      # opens http://localhost:8501
```
Five tabs (the new **Historical 1990-2022** tab uses the real station data): **Overview** (health, current weather, alerts), **Trends** (pick cities and a date range:
temperature, humidity, rainfall), **Analysis** (the five questions, charted) and **Pipeline health**
(checks, run history, data-quality issues). The sidebar has *Run pipeline now* (mock or live), *Refresh*
and *Generate report*. If the database is empty, load demo data first with `python -m src.main backfill --days 30`.
To keep it private to your machine add `--server.address localhost`.

## Sample output (real run; also in `docs/screenshots/`)
```
WEATHER DATA PIPELINE SYSTEM
=============================
SYSTEM STATUS: RUNNING  (health: OK)
Last Run: 2026-12-17T14:09:51Z
Status: Success
NEXT SCHEDULED RUN: 2026-12-17 15:09:51 UTC

CURRENT WEATHER SNAPSHOT:
  Chennai: 27.4°C, 67% humidity, Scattered clouds
  Delhi: 17.9°C, 39% humidity, Broken clouds
  ...
ALERTS (last 24h): 11
  * Heavy rain: Bangalore (13.45 mm/h > 10.0 mm/h)
  * High humidity: Kolkata (87% > 85%)

DATABASE STATISTICS:
  Total records: 87,194
  Cities tracked: 10
  Data coverage (24h): 99.2%
  Last error: None
```
> The screenshots are text captures of the real CLI output (`docs/screenshots/*.txt`), taken from the demo
> dataset when the project tracked 10 cities. Values in the demo database are synthetic. Replace with PNG screenshots of your own live-API
> run before submission if your rubric requires images.

## Project structure
```
config/      cities.json, thresholds.json, settings.example.env
database/    schema.sql (the live .db file is git-ignored; created by `init`)
dashboard.py  Streamlit web dashboard
src/         config, database, api_client, validators, etl_pipeline,
             scheduler, reporter, analytics, monitor, main (CLI)
tests/       57 unit + integration tests (incl. headless dashboard render) (pytest)
docs/        architecture, schema + ER diagram, API guide, ETL workflow, troubleshooting, deployment
scripts/     setup, Task Scheduler registration, backup, crontab example
logs/        sample_pipeline.log, sample_health.json (live logs are git-ignored)
reports/     sample generated report
```

## Testing
```bash
python -m pytest -v
```
57 tests cover validators (ranges, boundaries, types, timestamps), database constraints (FK, CHECK,
uniqueness, backup), API client (retry, 429, 401, missing key), ETL (partial failure, idempotency, rejects,
alert de-duplication, backfill), analytics (Pearson, slope, peak hours), monitoring and the scheduler.
Saved run: `docs/screenshots/04_tests.txt`.

## Documentation
[Architecture](docs/architecture.md) · [Database schema & ER diagram](docs/database_schema.md) ·
[API integration](docs/api_integration.md) · [ETL workflow](docs/etl_workflow.md) ·
[Troubleshooting](docs/troubleshooting.md) · [Deployment](docs/deployment.md)

## Notes
- Alert thresholds default to 35 °C / 85 % humidity (not the 30 °C / 75 % of the assignment's sample output,
  which would alert constantly in India). Edit `config/thresholds.json` to change.
