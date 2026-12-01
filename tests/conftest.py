import json
from pathlib import Path

import boto3
import pytest
from moto import mock_aws

from gridpulse import reference
from gridpulse.store import LocalStore, S3Store

STATIONS = (Path(__file__).resolve().parent.parent / "reference" / "stations.csv").read_bytes()


def fake_payload(day: str, *, wind_unit="km/h", hours=24, temp=10.0, spike_hour=None) -> bytes:
    """A response shaped like Open-Meteo's archive API, with values we control."""
    times = [f"{day}T{h:02d}:00" for h in range(hours)]
    temps = [temp + h * 0.1 for h in range(hours)]
    if spike_hour is not None:
        temps[spike_hour] = 999.0
    return json.dumps({
        "utc_offset_seconds": 0,
        "hourly_units": {"time": "iso8601", "temperature_2m": "°C", "wind_speed_10m": wind_unit,
                         "wind_direction_10m": "°", "shortwave_radiation": "W/m²"},
        "hourly": {"time": times, "temperature_2m": temps, "wind_speed_10m": [18.0] * hours,
                   "wind_direction_10m": [270] * hours, "shortwave_radiation": [100.0] * hours},
    }).encode()


def fake_fetch(lat, lon, day):
    return fake_payload(day)


@pytest.fixture
def local(tmp_path):
    store = LocalStore(tmp_path / "onprem")
    reference.promote(store, STATIONS, "test")
    return store


@pytest.fixture
def s3():
    with mock_aws():
        client = boto3.client("s3", region_name="us-east-1")
        client.create_bucket(Bucket="gp-test")
        store = S3Store("gp-test", client)
        reference.promote(store, STATIONS, "test")
        yield store
