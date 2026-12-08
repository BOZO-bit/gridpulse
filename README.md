# GridPulse

A small data pipeline that pulls hourly weather for four sample sites in Massachusetts and moves it through raw, clean and serving layers. It also checks data quality at every run, records lineage and audit events for every write, and proves the same pipeline gives the same result on local disk ("on-prem") and on S3 ("cloud").

The weather fields (air temperature, wind speed, wind direction, solar radiation) are the conditions that affect how much current an overhead power line can safely carry. **The sites are approximate city centres, not points on real power lines.**

![GridPulse dashboard, Weather view: daily maximum temperature for four Massachusetts sites, 1 Nov to 6 Dec 2026, with a 13-day stretch of no stored data shown as a labelled band](docs/dashboard-weather.png)

*The local dashboard's Weather view (live Open-Meteo data, 1 Nov to 6 Dec 2026). See [Dashboard](#dashboard) to run it.*

## What it shows

| Area | Where |
|---|---|
| Layered pipeline: raw → clean → serving, Parquet files, SQL with DuckDB | `gridpulse/ingest.py`, `transform.py`, `serve.py` |
| Data quality gate: completeness, accuracy, consistency; failed data goes to `quarantine/`, never to `serving/` | `gridpulse/quality.py` |
| Lineage in the OpenLineage format (spec 2-0-2): every step emits one START and one COMPLETE/FAIL event | `gridpulse/events.py` |
| Audit events beyond pipeline runs: reference-data changes (with a diff) and data overwrites (with before/after SHA-256) | `gridpulse/events.py`, `reference.py` |
| Conformance checks: events match their JSON Schemas, and every stored object is covered by lineage and audit | `gridpulse/conformance.py`, `schemas/` |
| Deployment parity: on-prem (local disk) vs cloud (S3 API) compared object by object | `gridpulse/parity.py`, `store.py` |

## Run it

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt      # Windows; use .venv/bin/python on Mac/Linux

python -m gridpulse promote-stations --profile onprem         # load reference/stations.csv as version 1
python -m gridpulse run --profile onprem --day 2026-11-01 --days 7
python -m gridpulse conform --profile onprem                  # governance check
python -m gridpulse parity --day 2026-11-01 --days 3          # on-prem vs S3 (emulated with moto)
python -m pytest -q                                           # 26 tests
```

## Dashboard

A login-protected web dashboard (FastAPI + plain HTML/JS, no outside chart libraries) that runs only on your computer.

```bash
python -m gridpulse set-login            # choose a user name's password (typing is hidden)
python -m gridpulse dashboard            # then open http://127.0.0.1:8050
```

It opens on **Run analysis**: pick a From and To date (anywhere from 1940 to yesterday, up to 3 years per run) or a quick range (last week, 30 days, year). The run happens in the background with a progress bar; when it finishes, the dashboard opens on **Weather** for exactly those dates. The other views are **Data quality** (all 12 checks per day, quarantined days) and **Lineage & audit** (audit log and OpenLineage events). The signed-in user is written to the audit log.

Long ranges are fetched with one API request per site per year of data (`ingest.range_fetcher`), not one per day: a year for 4 sites is 4 requests. Open-Meteo counts a request covering more than 2 weeks as several calls, so a year costs roughly 100 counted calls against the free limit of 10,000 a day. Measured on this laptop: one year of live data (35,040 hourly readings) fetched, checked and stored in 42 seconds.

Security: the server listens on 127.0.0.1 only. The password is stored only as a salted PBKDF2-SHA256 hash in `data/dashboard_account.json` (ignored by git). Sessions are random tokens held in memory, sent as an HttpOnly, SameSite=Strict cookie, and expire after 8 hours or when the server restarts. Every `/api` route except login returns 401 without a session. This is a single-user local tool, not hardened for the internet (no HTTPS, no rate limiting).

Data lands in `data/onprem/`. Query it with SQL:

```sql
-- in Python: duckdb.sql("...")
select * from 'data/onprem/serving/daily_summary/*/*.parquet' order by day, station_id;
```

## Data flow

```
Open-Meteo archive API ──► raw/weather/date=D/station=S.json      (as received; for ranges, that day's slice)
                                   │
                                   ▼  parse, standardise units (km/h → m/s), UTC
                            quality checks (SQL)
                          pass │            │ fail
                               ▼            ▼
              clean/weather/date=D     quarantine/weather/date=D
                               │
                               ▼  daily aggregate (SQL)
              serving/daily_summary/date=D

every step ──► events/lineage/*.json   (OpenLineage RunEvent)
             ► events/audit/*.json     (pipeline_run, reference_data_change, data_mutation)
reference/stations/vN.csv  ◄── promote-stations (versioned, audited)
quality/weather/date=D/report.json
```

## Profiles

- `onprem`: a local folder (`GRIDPULSE_ONPREM_ROOT`, default `data/onprem`).
- `cloud`: an S3 bucket (`GRIDPULSE_BUCKET`, default `gridpulse-cloud`) using your normal AWS credentials. Not yet tried against real AWS. The tests and the `parity` command use **moto**, an in-memory emulator of the S3 API.

## Verified results (1 Dec 2026)

- 7 days (1–7 Nov 2026) of live data: 672 clean rows, 4 sites × 24 hours × 7 days, all quality checks passed, conformance clean.
- Parity on 3 live days: 22 objects compared, no differences, 0 conformance problems on either profile.
- Sample serving rows for 1 Nov 2026: Worcester −0.1 to 13.9 °C, mean wind 2.18 m/s; Pittsfield −0.7 to 13.1 °C, mean wind 1.78 m/s.

## Known behaviour and limits

- **Raw files from a range run are a one-day slice of a longer response.** The command line (`run`) stores each API response byte for byte. The dashboard asks for a whole range per site and stores, for each day, the same JSON with the hourly arrays cut to that day; every other field is unchanged.

- **Re-fetching the same day logs raw-data mutations.** Every Open-Meteo response carries a `generationtime_ms` field that changes on each call, so the raw bytes really differ and the audit log records it. The clean and serving layers produce no mutation events, which shows the weather values themselves did not change.
- Silent overwrites are caught only for objects that already have a mutation history; the first overwrite of an object made outside the pipeline is not detected. Fix: record a hash per object in the lineage output facets.
- The lineage schema checks the *required* fields of the OpenLineage RunEvent only, not the full spec.
- Plausibility ranges in `quality.py` are working assumptions (see `docs/data-dictionary.md`).
- Open-Meteo data is used for a non-commercial learning project; check their terms before any other use.

## Roadmap

1. Real AWS S3 bucket for the `cloud` profile (with a billing alert).
2. Dockerfile and a Kubernetes CronJob, run locally.
3. Datastore evaluation with a benchmark: plain Parquet vs DuckDB database file vs Apache Iceberg, recorded as a decision record.
4. Optional: sample points along a real, publicly mapped transmission line, with the map source cited and the coordinates checked.
5. Swap the data source (e.g. inventory or demand data) to reuse the quality, lineage and audit layer for other domains.
