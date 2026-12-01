"""Data quality checks, written in SQL (DuckDB) over the clean table.

Dimensions: completeness (every station has every hour, no nulls), accuracy (values physically plausible),
consistency (no duplicate readings, every reading inside the day being loaded).
Any failed "error" check stops the data from reaching the serving layer.
"""
from __future__ import annotations

import duckdb
import pyarrow as pa

# Plausibility bounds. Assumptions, documented in docs/data-dictionary.md.
RANGES = {"temp_c": (-60, 60), "wind_ms": (0, 75), "wind_dir_deg": (0, 360), "ghi_wm2": (0, 1400)}


def _one(con, sql: str) -> int:
    return con.execute(sql).fetchone()[0]


def run_checks(table: pa.Table, station_ids: list[str], day: str) -> dict:
    con = duckdb.connect()
    con.register("t", table)
    con.register("expected", pa.table({"station_id": station_ids}))
    results = []

    def add(name, dimension, severity, failing, detail):
        results.append({"check": name, "dimension": dimension, "severity": severity,
                        "passed": failing == 0, "failing": failing, "detail": detail})

    add("every_station_present", "completeness", "error",
        _one(con, "select count(*) from expected e where e.station_id not in (select station_id from t)"),
        "stations in the reference list with no rows")
    add("24_hours_per_station", "completeness", "error",
        _one(con, """select count(*) from expected e left join
                     (select station_id, count(distinct ts_utc) n from t group by 1) c using (station_id)
                     where coalesce(c.n, 0) <> 24"""),
        "stations without exactly 24 distinct hours")
    for col in RANGES:
        add(f"{col}_not_null", "completeness", "warn",
            _one(con, f"select count(*) from t where {col} is null"), f"rows with null {col}")
    for col, (lo, hi) in RANGES.items():
        add(f"{col}_in_range", "accuracy", "error",
            _one(con, f"select count(*) from t where {col} < {lo} or {col} > {hi}"), f"{col} outside [{lo}, {hi}]")
    add("no_duplicate_readings", "consistency", "error",
        _one(con, "select count(*) from (select station_id, ts_utc from t group by 1, 2 having count(*) > 1)"),
        "(station_id, ts_utc) pairs that appear more than once")
    add("readings_inside_day", "consistency", "error",
        _one(con, f"select count(*) from t where cast(ts_utc as date) <> date '{day}'"),
        f"rows with a timestamp outside {day}")

    passed = all(r["passed"] for r in results if r["severity"] == "error")
    return {"day": day, "rows": table.num_rows, "passed": passed, "results": results}
