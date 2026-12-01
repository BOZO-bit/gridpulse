"""Clean layer: parse raw JSON into one typed table with standard units (UTC time, deg C, m/s, W/m2)."""
from __future__ import annotations

import io
import json
from datetime import datetime

import pyarrow as pa
import pyarrow.parquet as pq

SCHEMA = pa.schema([
    ("station_id", pa.string()),
    ("ts_utc", pa.timestamp("s")),  # naive timestamp, always UTC
    ("temp_c", pa.float64()),
    ("wind_ms", pa.float64()),
    ("wind_dir_deg", pa.float64()),
    ("ghi_wm2", pa.float64()),
    ("source_key", pa.string()),
])

WIND_TO_MS = {"km/h": 1 / 3.6, "m/s": 1.0}


def parse(payload: bytes, station_id: str, source_key: str) -> list[dict]:
    doc = json.loads(payload)
    units, h = doc["hourly_units"], doc["hourly"]
    if units.get("temperature_2m") != "°C":
        raise ValueError(f"{source_key}: unexpected temperature unit {units.get('temperature_2m')!r}")
    if units.get("wind_speed_10m") not in WIND_TO_MS:
        raise ValueError(f"{source_key}: unexpected wind unit {units.get('wind_speed_10m')!r}")
    if doc.get("utc_offset_seconds", 0) != 0:
        raise ValueError(f"{source_key}: times are not UTC")
    k = WIND_TO_MS[units["wind_speed_10m"]]
    rows = []
    for i, t in enumerate(h["time"]):
        wind = h["wind_speed_10m"][i]
        rows.append({
            "station_id": station_id, "ts_utc": datetime.fromisoformat(t),
            "temp_c": h["temperature_2m"][i], "wind_ms": None if wind is None else round(wind * k, 3),
            "wind_dir_deg": h["wind_direction_10m"][i], "ghi_wm2": h["shortwave_radiation"][i],
            "source_key": source_key,
        })
    return rows


def build_clean(store, raw_prefix: str) -> pa.Table:
    rows = []
    for key in store.list(raw_prefix + "/"):
        station_id = key.rsplit("station=", 1)[1].removesuffix(".json")
        rows += parse(store.get(key), station_id, key)
    return pa.Table.from_pylist(rows, schema=SCHEMA)


def to_parquet(table: pa.Table) -> bytes:
    buf = io.BytesIO()
    pq.write_table(table, buf)
    return buf.getvalue()


def from_parquet(data: bytes) -> pa.Table:
    return pq.read_table(io.BytesIO(data))
