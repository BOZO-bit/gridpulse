"""Reference data: the station list. Every promoted version is kept and audited."""
from __future__ import annotations

import csv
import io

from .events import EventLog, Step, sha256

PREFIX = "reference/stations"


def _versions(store) -> list[str]:
    return sorted(store.list(PREFIX + "/"), key=lambda k: int(k.rsplit("/v", 1)[1].removesuffix(".csv")))


def _rows(data: bytes) -> dict[str, dict]:
    return {r["station_id"]: r for r in csv.DictReader(io.StringIO(data.decode("utf-8")))}


def load_stations(store) -> list[dict]:
    versions = _versions(store)
    if not versions:
        raise RuntimeError("no station list promoted yet: run `gridpulse promote-stations` first")
    return list(_rows(store.get(versions[-1])).values())


def promote(store, data: bytes, actor: str) -> str | None:
    """Store a new version if the list changed. Returns the new key, or None when nothing changed."""
    versions = _versions(store)
    before = store.get(versions[-1]) if versions else b""
    if versions and sha256(before) == sha256(data):
        return None
    old, new = _rows(before) if before else {}, _rows(data)
    key = f"{PREFIX}/v{len(versions) + 1}.csv"
    log = EventLog(store)
    with Step(log, "gridpulse.promote_stations") as step:
        step.write(key, data, PREFIX, actor)
    log.audit("reference_data_change", actor, key, {
        "before_sha256": sha256(before) if before else None, "after_sha256": sha256(data),
        "added": sorted(new.keys() - old.keys()), "removed": sorted(old.keys() - new.keys()),
        "changed": sorted(k for k in new.keys() & old.keys() if new[k] != old[k]),
    })
    return key
