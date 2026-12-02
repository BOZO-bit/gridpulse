"""Raw layer: fetch hourly weather from the Open-Meteo archive API and keep each day's response as received.

For long date ranges, `range_fetcher` asks the API for a whole stretch per site in one request (far fewer
API calls) and hands the pipeline one day at a time: the same JSON with the hourly arrays cut to that day.
"""
from __future__ import annotations

import json
import urllib.parse
import urllib.request
from datetime import date, timedelta

API_NAMESPACE = "https://archive-api.open-meteo.com"
API_DATASET = "v1/archive"
VARIABLES = "temperature_2m,wind_speed_10m,wind_direction_10m,shortwave_radiation"
CHUNK_DAYS = 366  # longest stretch asked for in one request


def fetch_range(lat: float, lon: float, start: str, end: str, timeout: int = 60) -> bytes:
    q = urllib.parse.urlencode({"latitude": lat, "longitude": lon, "start_date": start, "end_date": end,
                                "hourly": VARIABLES, "timezone": "GMT"})
    with urllib.request.urlopen(f"{API_NAMESPACE}/{API_DATASET}?{q}", timeout=timeout) as r:
        return r.read()


def fetch_day(lat: float, lon: float, day: str, timeout: int = 30) -> bytes:
    return fetch_range(lat, lon, day, day, timeout)


def slice_day(payload: dict, day: str) -> bytes:
    """The response with every hourly array cut to one UTC day; all other fields unchanged."""
    keep = [i for i, t in enumerate(payload["hourly"]["time"]) if t.startswith(day)]
    out = dict(payload)
    out["hourly"] = {k: [v[i] for i in keep] for k, v in payload["hourly"].items()}
    return json.dumps(out).encode()


def range_fetcher(start: str, end: str, fetch=fetch_range, chunk_days: int = CHUNK_DAYS):
    """A per-day fetch function that makes one API request per site per chunk of up to `chunk_days` days."""
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    cache: dict = {}

    def per_day(lat: float, lon: float, day: str) -> bytes:
        idx = (date.fromisoformat(day) - first).days // chunk_days
        cs = first + timedelta(idx * chunk_days)
        ce = min(last, cs + timedelta(chunk_days - 1))
        key = (lat, lon, cs)
        if key not in cache:
            try:
                cache[key] = json.loads(fetch(lat, lon, cs.isoformat(), ce.isoformat()))
            except Exception as exc:  # remember the failure so the other days in this chunk don't retry it
                cache[key] = exc
        if isinstance(cache[key], Exception):
            raise cache[key]
        return slice_day(cache[key], day)
    return per_day


def raw_dataset(day: str) -> str:
    return f"raw/weather/date={day}"


def ingest(step, stations: list[dict], day: str, actor: str, fetch=fetch_day) -> None:
    for s in stations:
        payload = fetch(float(s["lat"]), float(s["lon"]), day)
        step.write(f"{raw_dataset(day)}/station={s['station_id']}.json", payload, raw_dataset(day), actor)
