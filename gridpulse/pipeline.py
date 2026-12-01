"""One daily run: ingest -> clean -> quality gate -> serve (or quarantine), with lineage and audit for every step."""
from __future__ import annotations

import json
import uuid

from . import ingest, quality, serve, transform
from .events import EventLog, Step
from .reference import PREFIX as STATIONS, load_stations

PIPELINE_JOB = "gridpulse.daily"


def run_day(store, day: str, actor: str, fetch=ingest.fetch_day) -> dict:
    log = EventLog(store)
    stations = load_stations(store)
    ids = [s["station_id"] for s in stations]
    run_id = str(uuid.uuid4())
    ns = store.namespace
    raw, clean_ds = ingest.raw_dataset(day), f"clean/weather/date={day}"
    log.lineage("START", run_id, PIPELINE_JOB, [(ns, STATIONS)])
    status, report = "failed", None
    try:
        with Step(log, "gridpulse.ingest", [(ingest.API_NAMESPACE, ingest.API_DATASET), (ns, STATIONS)]) as step:
            ingest.ingest(step, stations, day, actor, fetch)

        table = transform.build_clean(store, raw)
        report = quality.run_checks(table, ids, day)
        target = clean_ds if report["passed"] else f"quarantine/weather/date={day}"
        with Step(log, "gridpulse.clean", [(ns, raw)]) as step:
            step.write(f"{target}/part-0.parquet", transform.to_parquet(table), target, actor)
            step.write(f"quality/weather/date={day}/report.json", json.dumps(report, indent=1).encode(),
                       f"quality/weather/date={day}", actor)

        if report["passed"]:
            serving = f"serving/daily_summary/date={day}"
            with Step(log, "gridpulse.serve", [(ns, clean_ds)]) as step:
                step.write(f"{serving}/part-0.parquet", transform.to_parquet(serve.daily_summary(table)), serving, actor)
            status = "succeeded"
        else:
            status = "quarantined"
        return {"day": day, "status": status, "quality": report}
    finally:
        log.lineage("COMPLETE" if status != "failed" else "FAIL", run_id, PIPELINE_JOB, [(ns, STATIONS)])
        failed = [r["check"] for r in report["results"] if not r["passed"]] if report else []
        log.audit("pipeline_run", actor, f"weather/date={day}",
                  {"run_id": run_id, "status": status, "failed_checks": failed})
