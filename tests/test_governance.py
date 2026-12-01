import json

from conftest import STATIONS, fake_fetch, fake_payload
from gridpulse import conformance, parity, pipeline, reference
from gridpulse.events import EventLog

DAY = "2026-11-01"


def test_clean_run_is_conformant(local):
    pipeline.run_day(local, DAY, "test", fake_fetch)
    assert conformance.check(local) == []


def test_every_audit_type_is_emitted(local):
    pipeline.run_day(local, DAY, "test", fake_fetch)
    pipeline.run_day(local, DAY, "test", lambda lat, lon, d: fake_payload(d, temp=12.0))  # backfill with new data
    types = {e["event_type"] for e in EventLog(local).read("audit")}
    assert types == {"pipeline_run", "reference_data_change", "data_mutation"}
    assert conformance.check(local) == []


def test_missing_terminal_event_is_caught(local):
    pipeline.run_day(local, DAY, "test", fake_fetch)
    key = next(k for k in local.list("events/lineage/") if json.loads(local.get(k))["eventType"] == "COMPLETE")
    (local.root / key).unlink()
    assert any(p.startswith("[run-state]") for p in conformance.check(local))


def test_write_without_lineage_is_caught(local):
    pipeline.run_day(local, DAY, "test", fake_fetch)
    local.put("serving/side_table/x.parquet", b"sneaky")
    assert any("[unlineaged] serving/side_table/x.parquet" in p for p in conformance.check(local))


def test_invalid_audit_event_is_caught(local):
    pipeline.run_day(local, DAY, "test", fake_fetch)
    key = local.list("events/audit/")[0]
    e = json.loads(local.get(key))
    del e["actor"]
    local.put(key, json.dumps(e).encode())
    assert any(p.startswith("[schema] audit") and "'actor'" in p for p in conformance.check(local))


def test_silent_overwrite_breaks_audit_chain(local):
    pipeline.run_day(local, DAY, "test", fake_fetch)
    pipeline.run_day(local, DAY, "test", lambda lat, lon, d: fake_payload(d, temp=12.0))
    key = f"serving/daily_summary/date={DAY}/part-0.parquet"
    local.put(key, b"changed outside the pipeline")
    assert any(key in p and "does not match" in p for p in conformance.check(local))


def test_station_change_is_audited_with_diff(local):
    assert reference.promote(local, STATIONS, "test") is None  # unchanged -> no new version
    new = STATIONS + b"MA-LOW,Lowell (approx. city centre),42.64,-71.32\n"
    assert reference.promote(local, new, "test") == "reference/stations/v2.csv"
    change = [e for e in EventLog(local).read("audit") if e["event_type"] == "reference_data_change"][-1]
    assert change["details"]["added"] == ["MA-LOW"]
    assert conformance.check(local) == []


def test_onprem_and_s3_profiles_match(local, s3):
    for store in (local, s3):
        pipeline.run_day(store, DAY, "test", fake_fetch)
        assert conformance.check(store) == []
    r = parity.compare(local, s3)
    assert r["parity"], r
    assert r["objects_compared"] >= 8


def test_parity_detects_drift(local, s3):
    for store in (local, s3):
        pipeline.run_day(store, DAY, "test", fake_fetch)
    s3.put(f"raw/weather/date={DAY}/station=MA-BOS.json", fake_payload(DAY, temp=30.0))
    assert parity.compare(local, s3)["content_differs"] == [f"raw/weather/date={DAY}/station=MA-BOS.json"]
