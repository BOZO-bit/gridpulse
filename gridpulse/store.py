"""Storage profiles. The pipeline only talks to a Store, so the same code runs on-prem (local disk) and in the cloud (S3).

Keys always use forward slashes, e.g. "clean/weather/date=2026-11-01/part-0.parquet".
"""
from __future__ import annotations

import os
from pathlib import Path


class LocalStore:
    """On-prem profile: objects are files under a root folder."""

    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()
        self.namespace = self.root.as_uri()

    def _path(self, key: str) -> Path:
        return self.root.joinpath(*key.split("/"))

    def put(self, key: str, data: bytes) -> None:
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)

    def get(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def list(self, prefix: str = "") -> list[str]:
        # walk only the folder the prefix points into, not the whole store (keeps big stores fast)
        start = self._path(prefix.rsplit("/", 1)[0]) if "/" in prefix else self.root
        if not start.is_dir():
            return []
        keys = (p.relative_to(self.root).as_posix() for p in start.rglob("*") if p.is_file())
        return sorted(k for k in keys if k.startswith(prefix))


class S3Store:
    """Cloud profile: objects in an S3 bucket (real AWS, or the moto emulator in tests and demos)."""

    def __init__(self, bucket: str, client=None):
        import boto3

        self.bucket = bucket
        self.client = client or boto3.client("s3")
        self.namespace = f"s3://{bucket}"

    def put(self, key: str, data: bytes) -> None:
        self.client.put_object(Bucket=self.bucket, Key=key, Body=data)

    def get(self, key: str) -> bytes:
        return self.client.get_object(Bucket=self.bucket, Key=key)["Body"].read()

    def exists(self, key: str) -> bool:
        from botocore.exceptions import ClientError

        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
            return True
        except ClientError:
            return False

    def list(self, prefix: str = "") -> list[str]:
        keys = []
        for page in self.client.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=prefix):
            keys += [o["Key"] for o in page.get("Contents", [])]
        return sorted(keys)


def open_store(profile: str):
    if profile == "onprem":
        return LocalStore(os.environ.get("GRIDPULSE_ONPREM_ROOT", "data/onprem"))
    if profile == "cloud":
        return S3Store(os.environ.get("GRIDPULSE_BUCKET", "gridpulse-cloud"))
    raise ValueError(f"unknown profile {profile!r} (use onprem or cloud)")
