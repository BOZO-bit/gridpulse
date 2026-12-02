import json
import time
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from conftest import fake_fetch, fake_payload
from gridpulse import pipeline
from gridpulse.ingest import range_fetcher
from gridpulse.web.app import create_app
from gridpulse.web.auth import Auth, save_account

PW = "correct-horse-9"


def fake_range(lat, lon, start, end, **kw):
    """Like the archive API for start..end: one response with all the days' hours joined."""
    days, d = [], date.fromisoformat(start)
    while d <= date.fromisoformat(end):
        days.append(json.loads(fake_payload(d.isoformat(), **kw)))
        d += timedelta(1)
    out = days[0]
    out["hourly"] = {k: sum((p["hourly"][k] for p in days), []) for k in out["hourly"]}
    return json.dumps(out).encode()


@pytest.fixture
def account(tmp_path):
    f = tmp_path / "account.json"
    save_account(f, "tester", PW)
    return f


@pytest.fixture
def client(local, account):
    pipeline.run_day(local, "2026-11-01", "test", fake_fetch)
    return TestClient(create_app(local, Auth(account), fetch=fake_range))


def login(c, user="tester", pw=PW):
    return c.post("/api/login", json={"user": user, "password": pw})


def run_and_wait(c, start, end):
    r = c.post("/api/run", json={"start": start, "end": end})
    assert r.status_code == 202, r.text
    for _ in range(200):
        s = c.get("/api/run").json()
        if not s["running"]:
            return s
        time.sleep(0.05)
    raise AssertionError("run did not finish")


def test_everything_is_locked_until_login(client):
    for path in ["/api/me", "/api/overview", "/api/conformance", "/api/summary", "/api/quality", "/api/events", "/api/stations", "/api/run"]:
        assert client.get(path).status_code == 401, path
    assert client.post("/api/run", json={"start": "2026-11-02", "end": "2026-11-02"}).status_code == 401
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"


def test_wrong_password_or_user_is_refused(client):
    assert login(client, pw="wrong-password").status_code == 401
    assert login(client, user="someone").status_code == 401
    assert client.get("/api/me").status_code == 401


def test_login_cookie_is_httponly_and_logout_ends_session(client):
    r = login(client)
    assert r.status_code == 200
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert client.get("/api/me").json() == {"user": "tester"}
    client.post("/api/logout")
    assert client.get("/api/me").status_code == 401


def test_account_file_never_holds_the_password(tmp_path):
    f = tmp_path / "a.json"
    save_account(f, "tester", PW)
    assert PW not in f.read_text()
    with pytest.raises(ValueError):
        save_account(f, "tester", "short")


def test_data_endpoints(client):
    login(client)
    o = client.get("/api/overview").json()
    assert (o["stations"], o["days_checked"], o["days_passed"], o["clean_rows"]) == (4, 1, 1, 96)
    assert client.get("/api/conformance").json() == {"problems": []}
    rows = client.get("/api/summary").json()
    assert len(rows) == 4 and rows[0]["day"] == "2026-11-01" and rows[0]["hours"] == 24
    q = client.get("/api/quality").json()
    assert q["quarantined"] == [] and len(q["reports"][0]["results"]) == 12
    ev = client.get("/api/events").json()
    assert {e["event_type"] for e in ev["audit"]} == {"reference_data_change", "pipeline_run"}
    assert ev["lineage"] and all(e["type"] in {"START", "COMPLETE", "FAIL"} for e in ev["lineage"])


def test_from_to_run_covers_every_day_and_records_the_user(client):
    login(client)
    s = run_and_wait(client, "2026-10-01", "2026-10-31")
    assert (s["total"], s["done"], s["counts"]["succeeded"], s["problems"]) == (31, 31, 31, [])
    days = {r["day"] for r in client.get("/api/summary").json()}
    assert {"2026-10-01", "2026-10-15", "2026-10-31"} <= days and len(days) == 32  # + 1 Nov from the fixture
    runs = [e for e in client.get("/api/events").json()["audit"] if e["event_type"] == "pipeline_run"]
    assert runs[0]["actor"] == "tester"
    assert client.get("/api/conformance").json()["problems"] == []


def test_bad_day_inside_a_range_is_quarantined(local, account):
    def spiky(lat, lon, start, end):  # 999 °C at 05:00 on 2026-11-03 only
        out = json.loads(fake_range(lat, lon, start, end))
        out["hourly"]["temperature_2m"][out["hourly"]["time"].index("2026-11-03T05:00")] = 999.0
        return json.dumps(out).encode()
    c = TestClient(create_app(local, Auth(account), fetch=spiky))
    login(c)
    s = run_and_wait(c, "2026-11-02", "2026-11-04")
    assert s["counts"] == {"succeeded": 2, "quarantined": 1, "failed": 0}
    assert s["problems"][0]["day"] == "2026-11-03" and "temp_c_in_range" in s["problems"][0]["failed"]
    assert "2026-11-03" not in {r["day"] for r in c.get("/api/summary").json()}  # never reached serving


def test_run_rejects_bad_ranges(client):
    login(client)
    bad = [("1 Nov", "2026-11-02"), ("2026-11-05", "2026-11-01"), ("1939-12-31", "1940-01-02"),
           ("2026-11-01", (date.today()).isoformat()), ("2020-01-01", "2023-01-01")]
    for start, end in bad:
        assert client.post("/api/run", json={"start": start, "end": end}).status_code == 422, (start, end)


def test_range_fetcher_makes_one_call_per_site_per_chunk():
    calls = []
    def counting(lat, lon, start, end):
        calls.append((lat, start, end))
        return fake_range(lat, lon, start, end)
    per_day = range_fetcher("2026-01-01", "2026-01-10", counting, chunk_days=4)
    for d in range(1, 11):
        p = json.loads(per_day(1.0, 2.0, f"2026-01-{d:02d}"))
        assert len(p["hourly"]["time"]) == 24 and all(t.startswith(f"2026-01-{d:02d}") for t in p["hourly"]["time"])
    assert calls == [(1.0, "2026-01-01", "2026-01-04"), (1.0, "2026-01-05", "2026-01-08"), (1.0, "2026-01-09", "2026-01-10")]


def test_range_fetcher_does_not_retry_a_failed_chunk_every_day():
    calls = []
    def broken(lat, lon, start, end):
        calls.append(start)
        raise OSError("network down")
    per_day = range_fetcher("2026-01-01", "2026-01-05", broken)
    for d in range(1, 6):
        with pytest.raises(OSError):
            per_day(1.0, 2.0, f"2026-01-{d:02d}")
    assert calls == ["2026-01-01"]
