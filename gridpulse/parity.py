"""Deployment parity: does the same input produce the same data and the same event shape on two profiles?"""
from __future__ import annotations

import json
from collections import Counter

from .events import EventLog, sha256
from .transform import from_parquet

LAYERS = ("reference/", "raw/", "clean/", "quarantine/", "quality/", "serving/")


def _fingerprint(key: str, data: bytes) -> str:
    """Parquet is compared by content (sorted rows), everything else byte for byte."""
    if key.endswith(".parquet"):
        rows = sorted(json.dumps(r, sort_keys=True, default=str) for r in from_parquet(data).to_pylist())
        return sha256("\n".join(rows).encode())
    return sha256(data)


def _snapshot(store) -> dict[str, str]:
    return {k: _fingerprint(k, store.get(k)) for k in store.list() if k.startswith(LAYERS)}


def _event_shape(store) -> Counter:
    log = EventLog(store)
    shape = Counter((e["job"]["name"], e["eventType"]) for e in log.read("lineage"))
    shape.update(("audit", e["event_type"]) for e in log.read("audit"))
    return shape


def compare(a, b) -> dict:
    sa, sb = _snapshot(a), _snapshot(b)
    ea, eb = _event_shape(a), _event_shape(b)
    report = {
        "only_in_a": sorted(sa.keys() - sb.keys()),
        "only_in_b": sorted(sb.keys() - sa.keys()),
        "content_differs": sorted(k for k in sa.keys() & sb.keys() if sa[k] != sb[k]),
        "event_shape_differs": sorted(f"{k}: {ea[k]} vs {eb[k]}" for k in ea.keys() | eb.keys() if ea[k] != eb[k]),
        "objects_compared": len(sa.keys() & sb.keys()),
    }
    report["parity"] = not any(report[k] for k in ("only_in_a", "only_in_b", "content_differs", "event_shape_differs"))
    return report
