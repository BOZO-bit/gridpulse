"""Raw layer: fetch hourly weather from the Open-Meteo archive API and keep the response exactly as received."""
from __future__ import annotations

import urllib.parse
import urllib.request

API_NAMESPACE = "https://archive-api.open-meteo.com"
API_DATASET = "v1/archive"
VARIABLES = "temperature_2m,wind_speed_10m,wind_direction_10m,shortwave_radiation"


def fetch_day(lat: float, lon: float, day: str, timeout: int = 30) -> bytes:
    q = urllib.parse.urlencode({"latitude": lat, "longitude": lon, "start_date": day, "end_date": day,
                                "hourly": VARIABLES, "timezone": "GMT"})
    with urllib.request.urlopen(f"{API_NAMESPACE}/{API_DATASET}?{q}", timeout=timeout) as r:
        return r.read()


def raw_dataset(day: str) -> str:
    return f"raw/weather/date={day}"


def ingest(step, stations: list[dict], day: str, actor: str, fetch=fetch_day) -> None:
    for s in stations:
        payload = fetch(float(s["lat"]), float(s["lon"]), day)
        step.write(f"{raw_dataset(day)}/station={s['station_id']}.json", payload, raw_dataset(day), actor)
