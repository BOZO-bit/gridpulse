"""Governance conformance: do the events in a store match the schemas, and do they cover everything that was written?

Rules
  1. Every lineage and audit event validates against its JSON Schema.
  2. Every lineage run has exactly one START and exactly one of COMPLETE / ABORT / FAIL (OpenLineage spec rule).
  3. Every data object sits inside a dataset that some finished lineage run declares as an output (no unlineaged writes).
  4. Every promoted station-list version has a reference_data_change audit event.
  5. Every pipeline run has a pipeline_run audit event.
  6. For every object with data_mutation audits, the hashes chain and the last one matches what is stored now.
"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from jsonschema import Draft202012Validator

from .events import TERMINAL, EventLog, sha256
from .pipeline import PIPELINE_JOB
from .reference import PREFIX as STATIONS

SCHEMAS = Path(__file__).resolve().parent.parent / "schemas"


def _validator(name: str) -> Draft202012Validator:
    schema = json.loads((SCHEMAS / name).read_text(encoding="utf-8"))
    return Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)


def check(store) -> list[str]:
    log = EventLog(store)
    lineage, audit = log.read("lineage"), log.read("audit")
    problems: list[str] = []

    for kind, events, v in (("lineage", lineage, _validator("lineage_event.schema.json")),
                            ("audit", audit, _validator("audit_event.schema.json"))):
        for e in events:
            for err in v.iter_errors(e):
                problems.append(f"[schema] {kind} event {e.get('run', {}).get('runId') or e.get('event_id')}: {err.message}")

    runs = defaultdict(list)
    for e in lineage:
        runs[e.get("run", {}).get("runId")].append(e)
    for run_id, events in runs.items():
        types = [e.get("eventType") for e in events]
        job = events[0].get("job", {}).get("name")
        if types.count("START") != 1 or sum(t in TERMINAL for t in types) != 1:
            problems.append(f"[run-state] {job} run {run_id}: expected 1 START and 1 terminal event, got {types}")

    declared = {o["name"] for e in lineage if e.get("eventType") in TERMINAL for o in e.get("outputs", [])}
    for key in store.list():
        if key.startswith("events/"):
            continue
        if not any(key.startswith(d + "/") for d in declared):
            problems.append(f"[unlineaged] {key} was written but no lineage run declares it as an output")

    audited = defaultdict(list)
    for e in audit:
        audited[e.get("event_type")].append(e)
    ref_targets = {e["target"] for e in audited["reference_data_change"]}
    for key in store.list(STATIONS + "/"):
        if key not in ref_targets:
            problems.append(f"[audit] {key} has no reference_data_change audit event")

    run_audits = {e["details"].get("run_id") for e in audited["pipeline_run"]}
    for run_id, events in runs.items():
        if events[0].get("job", {}).get("name") == PIPELINE_JOB and run_id not in run_audits:
            problems.append(f"[audit] pipeline run {run_id} has no pipeline_run audit event")

    chains = defaultdict(list)
    for e in audited["data_mutation"]:  # already oldest first
        chains[e["target"]].append(e["details"])
    for key, chain in chains.items():
        for a, b in zip(chain, chain[1:]):
            if a["after_sha256"] != b["before_sha256"]:
                problems.append(f"[audit] {key}: mutation history has a gap (an overwrite was not audited)")
        if not store.exists(key) or sha256(store.get(key)) != chain[-1]["after_sha256"]:
            problems.append(f"[audit] {key}: stored data does not match the last audited version")

    return problems
