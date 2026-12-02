"""Command line.

  python -m gridpulse promote-stations --profile onprem
  python -m gridpulse run --profile onprem --day 2026-11-01 [--days 7]
  python -m gridpulse conform --profile onprem
  python -m gridpulse parity --day 2026-11-01      # on-prem disk vs emulated S3, same input
  python -m gridpulse set-login                    # create the dashboard account (password is hidden)
  python -m gridpulse dashboard                    # local dashboard at http://127.0.0.1:8050
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

from . import conformance, parity, pipeline, reference
from .ingest import fetch_day
from .store import LocalStore, S3Store, open_store

DEFAULT_STATIONS = Path(__file__).resolve().parent.parent / "reference" / "stations.csv"


def _days(start: str, n: int) -> list[str]:
    d = date.fromisoformat(start)
    return [(d + timedelta(i)).isoformat() for i in range(n)]


def _cached(fetch):
    cache = {}

    def inner(lat, lon, day):
        if (lat, lon, day) not in cache:
            cache[(lat, lon, day)] = fetch(lat, lon, day)
        return cache[(lat, lon, day)]
    return inner


def cmd_parity(args, actor) -> int:
    from moto import mock_aws
    import boto3

    fetch = _cached(fetch_day)  # both profiles get byte-identical input
    with mock_aws(), tempfile.TemporaryDirectory() as tmp:
        client = boto3.client("s3", region_name="us-east-1")
        client.create_bucket(Bucket="gridpulse-parity")
        stores = {"onprem": LocalStore(tmp), "cloud (emulated S3)": S3Store("gridpulse-parity", client)}
        for name, store in stores.items():
            reference.promote(store, Path(args.stations).read_bytes(), actor)
            for day in _days(args.day, args.days):
                print(f"{name}: {day} -> {pipeline.run_day(store, day, actor, fetch)['status']}")
            print(f"{name}: conformance problems = {len(conformance.check(store))}")
        report = parity.compare(*stores.values())
    print(json.dumps(report, indent=1))
    return 0 if report["parity"] else 1


def account_file() -> Path:
    return Path(os.environ.get("GRIDPULSE_ACCOUNT", "data/dashboard_account.json"))


def cmd_set_login(user: str) -> int:
    from .web.auth import save_account

    pw = getpass.getpass(f"New dashboard password for '{user}' (typing is hidden): ")
    if pw != getpass.getpass("Type it again: "):
        print("The passwords did not match. Nothing was saved.")
        return 1
    try:
        save_account(account_file(), user, pw)
    except ValueError as exc:
        print(f"{exc}. Nothing was saved.")
        return 1
    print(f"Saved. Sign in to the dashboard as '{user}'. (Stored only as a salted hash in {account_file()})")
    return 0


def cmd_dashboard(args) -> int:
    import uvicorn

    from .web.app import create_app
    from .web.auth import Auth

    auth = Auth(account_file())
    if not auth.has_account():
        print("No dashboard account yet. Run first:  python -m gridpulse set-login")
        return 1
    print(f"GridPulse dashboard: http://127.0.0.1:{args.port}   (Ctrl+C to stop)")
    uvicorn.run(create_app(open_store(args.profile), auth), host="127.0.0.1", port=args.port, log_level="warning")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="gridpulse")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("promote-stations"); p.add_argument("--profile", default="onprem")
    p.add_argument("--file", default=str(DEFAULT_STATIONS))
    p = sub.add_parser("run"); p.add_argument("--profile", default="onprem")
    p.add_argument("--day", required=True); p.add_argument("--days", type=int, default=1)
    p = sub.add_parser("conform"); p.add_argument("--profile", default="onprem")
    p = sub.add_parser("parity"); p.add_argument("--day", required=True); p.add_argument("--days", type=int, default=1)
    p.add_argument("--stations", default=str(DEFAULT_STATIONS))
    p = sub.add_parser("set-login"); p.add_argument("--user", default=None)
    p = sub.add_parser("dashboard"); p.add_argument("--profile", default="onprem")
    p.add_argument("--port", type=int, default=8050)
    ap.add_argument("--actor", default=None, help="name recorded in audit events (default: your OS user)")
    args = ap.parse_args(argv)
    actor = args.actor or getpass.getuser()

    if args.cmd == "parity":
        return cmd_parity(args, actor)
    if args.cmd == "set-login":
        return cmd_set_login(args.user or actor)
    if args.cmd == "dashboard":
        return cmd_dashboard(args)
    store = open_store(args.profile)
    if args.cmd == "promote-stations":
        key = reference.promote(store, Path(args.file).read_bytes(), actor)
        print(f"promoted {key}" if key else "station list unchanged, nothing promoted")
    elif args.cmd == "run":
        failed = 0
        for day in _days(args.day, args.days):
            r = pipeline.run_day(store, day, actor)
            bad = [c["check"] for c in r["quality"]["results"] if not c["passed"]]
            print(f"{day}: {r['status']} ({r['quality']['rows']} rows){'  failed: ' + ', '.join(bad) if bad else ''}")
            failed += r["status"] != "succeeded"
        return 1 if failed else 0
    elif args.cmd == "conform":
        problems = conformance.check(store)
        print("\n".join(problems) or "conformant: all events valid and complete")
        return 1 if problems else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
