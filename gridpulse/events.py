"""Lineage events (OpenLineage RunEvent format) and audit events, stored append-only next to the data.

OpenLineage spec used: https://openlineage.io/spec/2-0-2/OpenLineage.json
"""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone

PRODUCER = "urn:gridpulse:0.1"
SCHEMA_URL = "https://openlineage.io/spec/2-0-2/OpenLineage.json#/$defs/RunEvent"
JOB_NAMESPACE = "gridpulse"
TERMINAL = {"COMPLETE", "ABORT", "FAIL"}


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class EventLog:
    def __init__(self, store):
        self.store = store

    def _put(self, kind: str, event: dict) -> None:
        key = f"events/{kind}/{event_time_day(event)}/{uuid.uuid4()}.json"
        self.store.put(key, json.dumps(event, indent=1).encode())

    def lineage(self, event_type: str, run_id: str, job: str, inputs=(), outputs=()) -> None:
        self._put("lineage", {
            "eventTime": now(), "producer": PRODUCER, "schemaURL": SCHEMA_URL, "eventType": event_type,
            "run": {"runId": run_id}, "job": {"namespace": JOB_NAMESPACE, "name": job},
            "inputs": [{"namespace": ns, "name": n} for ns, n in inputs],
            "outputs": [{"namespace": ns, "name": n} for ns, n in outputs],
        })

    def audit(self, event_type: str, actor: str, target: str, details: dict) -> None:
        self._put("audit", {
            "schema_version": "1.0", "event_id": str(uuid.uuid4()), "event_time": now(),
            "event_type": event_type, "actor": actor, "target": target, "details": details,
        })

    def read(self, kind: str) -> list[dict]:
        """All events of one kind, oldest first."""
        events = [json.loads(self.store.get(k)) for k in self.store.list(f"events/{kind}/")]
        return sorted(events, key=lambda e: e.get("eventTime") or e.get("event_time") or "")


def event_time_day(event: dict) -> str:
    return (event.get("eventTime") or event.get("event_time"))[:10]


class Step:
    """One pipeline step = one OpenLineage run: START on entry, COMPLETE or FAIL on exit."""

    def __init__(self, log: EventLog, job: str, inputs=()):
        self.log, self.job, self.inputs = log, job, list(inputs)
        self.outputs: list[tuple[str, str]] = []
        self.run_id = str(uuid.uuid4())

    def __enter__(self):
        self.log.lineage("START", self.run_id, self.job, self.inputs)
        return self

    def __exit__(self, exc_type, exc, tb):
        self.log.lineage("FAIL" if exc_type else "COMPLETE", self.run_id, self.job, self.inputs, self.outputs)
        return False

    def write(self, key: str, data: bytes, dataset: str, actor: str) -> None:
        """Write an object, record it as an output, and audit it if it overwrites different data."""
        store = self.log.store
        if store.exists(key):
            before = sha256(store.get(key))
            after = sha256(data)
            if before != after:
                self.log.audit("data_mutation", actor, key, {"before_sha256": before, "after_sha256": after,
                                                             "run_id": self.run_id, "job": self.job})
        store.put(key, data)
        out = (store.namespace, dataset)
        if out not in self.outputs:
            self.outputs.append(out)
