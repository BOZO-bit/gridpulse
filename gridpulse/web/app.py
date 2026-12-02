"""FastAPI app: a login page, a dashboard page, and a JSON API over the GridPulse store.

Every /api route except login needs a valid session cookie. The server is meant to listen on 127.0.0.1 only.
"""
from __future__ import annotations

import json
import threading
from datetime import date, timedelta
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .. import conformance, pipeline, reference, transform
from ..events import EventLog
from ..ingest import fetch_range, range_fetcher
from .auth import SESSION_SECONDS, Auth

STATIC = Path(__file__).resolve().parent / "static"
COOKIE = "gp_session"
MAX_RUN_DAYS = 1096  # 3 years per run
FIRST_DAY = date(1940, 1, 1)  # start of the ERA5 archive
MAX_AUDIT = 500


class Login(BaseModel):
    user: str
    password: str


class RunRequest(BaseModel):
    start: str
    end: str


def _day_of(key: str) -> str:
    return key.split("date=", 1)[1].split("/", 1)[0]


def create_app(store, auth: Auth, fetch=fetch_range) -> FastAPI:
    """`fetch(lat, lon, start, end)` returns one API response covering start..end (tests pass a fake)."""
    app = FastAPI(title="GridPulse dashboard", docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    job = {"running": False, "start": None, "end": None, "total": 0, "done": 0, "results": [], "user": None}
    job_lock = threading.Lock()

    def run_job(start: date, n: int, user: str) -> None:
        per_day = range_fetcher(start.isoformat(), (start + timedelta(n - 1)).isoformat(), fetch)
        for i in range(n):
            day = (start + timedelta(i)).isoformat()
            try:
                r = pipeline.run_day(store, day, user, per_day)
                res = {"day": day, "status": r["status"], "rows": r["quality"]["rows"],
                       "failed": [c["check"] for c in r["quality"]["results"] if not c["passed"]]}
            except Exception as exc:  # report the failure for this day and carry on with the next
                res = {"day": day, "status": "failed", "rows": 0, "failed": [], "error": str(exc)}
            with job_lock:
                job["results"].append(res)
                job["done"] = i + 1
        with job_lock:
            job["running"] = False

    def current_user(request: Request) -> str:
        user = auth.user_for(request.cookies.get(COOKIE))
        if not user:
            raise HTTPException(401, "not logged in")
        return user

    # ---- pages ----
    @app.get("/")
    def home(request: Request):
        if not auth.user_for(request.cookies.get(COOKIE)):
            return RedirectResponse("/login", 303)
        return FileResponse(STATIC / "index.html")

    @app.get("/login")
    def login_page():
        return FileResponse(STATIC / "login.html")

    # ---- session ----
    @app.post("/api/login")
    def login(body: Login, response: Response):
        if not auth.has_account():
            raise HTTPException(503, "no dashboard account yet: run `python -m gridpulse set-login`")
        token = auth.login(body.user, body.password)
        if not token:
            raise HTTPException(401, "wrong user name or password")
        response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, httponly=True, samesite="strict")
        return {"user": body.user}

    @app.post("/api/logout")
    def logout(request: Request, response: Response):
        auth.logout(request.cookies.get(COOKIE))
        response.delete_cookie(COOKIE)
        return {"ok": True}

    @app.get("/api/me")
    def me(user: str = Depends(current_user)):
        return {"user": user}

    # ---- data ----
    @app.get("/api/overview")
    def overview(user: str = Depends(current_user)):
        reports = [json.loads(store.get(k)) for k in store.list("quality/weather/") if k.endswith("report.json")]
        runs = [e for e in EventLog(store).read("audit") if e["event_type"] == "pipeline_run"]
        stations = reference.load_stations(store) if store.list(reference.PREFIX + "/") else []
        return {
            "stations": len(stations),
            "days_checked": len(reports),
            "days_passed": sum(r["passed"] for r in reports),
            "days_quarantined": len({_day_of(k) for k in store.list("quarantine/weather/")}),
            "clean_rows": sum(r["rows"] for r in reports if r["passed"]),
            "last_run": runs[-1] if runs else None,
        }

    @app.get("/api/conformance")
    def conformance_check(user: str = Depends(current_user)):
        # separate from /api/overview because it re-reads every event file (seconds on a multi-year store)
        return {"problems": conformance.check(store)}

    @app.get("/api/summary")
    def summary(user: str = Depends(current_user)):
        rows = []
        for key in store.list("serving/daily_summary/"):
            for r in transform.from_parquet(store.get(key)).to_pylist():
                r["day"] = r["day"].isoformat() if hasattr(r["day"], "isoformat") else str(r["day"])
                rows.append(r)
        return sorted(rows, key=lambda r: (r["day"], r["station_id"]))

    @app.get("/api/quality")
    def quality(user: str = Depends(current_user)):
        reports = [json.loads(store.get(k)) for k in store.list("quality/weather/") if k.endswith("report.json")]
        quarantined = sorted({_day_of(k) for k in store.list("quarantine/weather/")})
        return {"reports": sorted(reports, key=lambda r: r["day"], reverse=True), "quarantined": quarantined}

    @app.get("/api/events")
    def events(user: str = Depends(current_user)):
        log = EventLog(store)
        lineage = [{"time": e["eventTime"], "type": e["eventType"], "job": e["job"]["name"],
                    "run_id": e["run"]["runId"], "inputs": [i["name"] for i in e["inputs"]],
                    "outputs": [o["name"] for o in e["outputs"]]} for e in log.read("lineage")]
        return {"audit": log.read("audit")[::-1][:MAX_AUDIT], "lineage": lineage[::-1][:300]}

    @app.get("/api/stations")
    def stations(user: str = Depends(current_user)):
        versions = store.list(reference.PREFIX + "/")
        return {"current": reference.load_stations(store) if versions else [], "versions": versions}

    @app.post("/api/run", status_code=202)
    def run(body: RunRequest, user: str = Depends(current_user)):
        try:
            start, end = date.fromisoformat(body.start), date.fromisoformat(body.end)
        except ValueError:
            raise HTTPException(422, "dates must look like 2026-11-01")
        if end < start:
            raise HTTPException(422, "the To date is before the From date")
        if start < FIRST_DAY:
            raise HTTPException(422, "the weather archive starts on 1940-01-01")
        if end >= date.today():
            raise HTTPException(422, "only days up to yesterday are in the weather archive")
        n = (end - start).days + 1
        if n > MAX_RUN_DAYS:
            raise HTTPException(422, f"at most {MAX_RUN_DAYS} days (3 years) per run; split longer stretches")
        with job_lock:
            if job["running"]:
                raise HTTPException(409, "a run is already in progress")
            job.update(running=True, start=start.isoformat(), end=end.isoformat(), total=n, done=0,
                       results=[], user=user)
        threading.Thread(target=run_job, args=(start, n, user), daemon=True).start()
        return run_status(user)

    @app.get("/api/run")
    def run_status(user: str = Depends(current_user)):
        with job_lock:
            res = list(job["results"])
            counts = {s: sum(r["status"] == s for r in res) for s in ("succeeded", "quarantined", "failed")}
            return {k: job[k] for k in ("running", "start", "end", "total", "done", "user")} | {
                "counts": counts, "problems": [r for r in res if r["status"] != "succeeded"][:200]}

    return app
