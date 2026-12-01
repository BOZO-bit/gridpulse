import json

import pytest

from conftest import fake_fetch, fake_payload
from gridpulse import pipeline, quality, transform

DAY = "2026-11-01"


def test_wind_converted_to_metres_per_second():
    rows = transform.parse(fake_payload(DAY), "X", "k")
    assert rows[0]["wind_ms"] == 5.0  # 18 km/h


def test_unknown_unit_is_rejected():
    with pytest.raises(ValueError, match="wind unit"):
        transform.parse(fake_payload(DAY, wind_unit="mph"), "X", "k")


def test_good_day_reaches_serving(local):
    r = pipeline.run_day(local, DAY, "test", fake_fetch)
    assert r["status"] == "succeeded"
    summary = transform.from_parquet(local.get(f"serving/daily_summary/date={DAY}/part-0.parquet"))
    assert summary.num_rows == 4 and set(summary.column("hours").to_pylist()) == {24}


def test_outlier_is_quarantined_not_served(local):
    def fetch(lat, lon, day):
        return fake_payload(day, spike_hour=5) if lat == 42.26 else fake_payload(day)

    r = pipeline.run_day(local, DAY, "test", fetch)
    assert r["status"] == "quarantined"
    assert local.list(f"quarantine/weather/date={DAY}/")
    assert not local.list("serving/") and not local.list("clean/")
    failed = {c["check"] for c in r["quality"]["results"] if not c["passed"]}
    assert failed == {"temp_c_in_range"}


def test_missing_hours_fail_completeness(local):
    def fetch(lat, lon, day):
        return fake_payload(day, hours=20) if lat == 42.36 else fake_payload(day)

    r = pipeline.run_day(local, DAY, "test", fetch)
    assert r["status"] == "quarantined"
    assert not next(c for c in r["quality"]["results"] if c["check"] == "24_hours_per_station")["passed"]


def test_duplicates_and_out_of_day_rows_fail_consistency():
    rows = transform.parse(fake_payload(DAY), "A", "k")
    rows.append(dict(rows[0]))
    rows += transform.parse(fake_payload("2026-11-02"), "A", "k")[:1]
    table = transform.pa.Table.from_pylist(rows, schema=transform.SCHEMA)
    rep = quality.run_checks(table, ["A"], DAY)
    failed = {c["check"] for c in rep["results"] if not c["passed"]}
    assert {"no_duplicate_readings", "readings_inside_day"} <= failed


def test_quality_report_is_stored(local):
    pipeline.run_day(local, DAY, "test", fake_fetch)
    rep = json.loads(local.get(f"quality/weather/date={DAY}/report.json"))
    assert rep["passed"] and rep["rows"] == 96
