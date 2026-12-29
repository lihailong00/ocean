"""Runs the real app as a separate process on a throwaway database.

Tests talk to it over HTTP. They read the database directly only to check facts
that must not depend on the code under test, such as row counts.
"""
from __future__ import annotations

import csv
import io
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from app.seed import ensure_database

ROOT = Path(__file__).resolve().parent.parent
ALICE, BOB = "alice@east.test", "bob@west.test"


class Response:
    def __init__(self, status: int, headers: Any, body: bytes):
        self.status, self.headers, self.body = status, headers, body

    @property
    def json(self) -> Any:
        return json.loads(self.body)

    @property
    def rows(self) -> list[list[str]]:
        return list(csv.reader(io.StringIO(self.body.decode("utf-8"), newline="")))


class Server:
    def __init__(self, database: Path):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        self.process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(self.port),
             "--log-level", "critical"],
            cwd=ROOT,
            env={**os.environ, "OCEAN_DB": str(database)},
        )
        deadline = time.monotonic() + 30
        while True:
            try:
                self.call("GET", "/api/actors")
                return
            except urllib.error.URLError:
                if self.process.poll() is not None or time.monotonic() > deadline:
                    self.stop()
                    raise RuntimeError("The app did not start")
                time.sleep(0.1)

    def request(
        self, method: str, path: str, actor: str | None = None, body: Any = None,
        key: str | None = None, **params: Any,
    ) -> urllib.request.Request:
        url = f"http://127.0.0.1:{self.port}{path}"
        if params:
            url += "?" + urllib.parse.urlencode(params)
        headers = {"Content-Type": "application/json"}
        if actor:
            headers["X-Actor"] = actor
        if key:
            headers["Idempotency-Key"] = key
        data = None if body is None else json.dumps(body).encode()
        return urllib.request.Request(url, data=data, headers=headers, method=method)

    def call(self, method: str, path: str, actor: str | None = None, **kwargs: Any) -> Response:
        try:
            with urllib.request.urlopen(
                self.request(method, path, actor, **kwargs), timeout=90
            ) as r:
                return Response(r.status, r.headers, r.read())
        except urllib.error.HTTPError as error:
            with error:
                return Response(error.code, error.headers, error.read())

    def stop(self) -> None:
        self.process.kill()
        self.process.wait()


class AppTest(unittest.TestCase):
    """Each test class gets its own database and server."""

    large_rows = 0

    @classmethod
    def setUpClass(cls) -> None:
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(folder.cleanup)
        cls.database = Path(folder.name) / "test.db"
        ensure_database(cls.database, cls.large_rows)
        cls.server = cls.start_server()

    @classmethod
    def start_server(cls) -> Server:
        server = Server(cls.database)
        cls.addClassCleanup(server.stop)
        return server

    def sql(self, statement: str, *params: Any) -> list[tuple]:
        conn = sqlite3.connect(self.database, timeout=30)
        try:
            with conn:
                return conn.execute(statement, params).fetchall()
        finally:
            conn.close()

    def scalar(self, statement: str, *params: Any) -> Any:
        return self.sql(statement, *params)[0][0]

    def counts(self) -> tuple[int, int, int]:
        return tuple(
            self.scalar(f"SELECT count(*) FROM {table}")
            for table in ("certificates", "audit_events", "bulk_operations")
        )

    def course(self, tenant: str, title: str) -> int:
        return self.scalar(
            "SELECT k.id FROM courses k JOIN tenants t ON t.id = k.tenant_id"
            " WHERE t.name = ? AND k.title = ?", tenant, title,
        )

    def serials(self, tenant: str) -> set[str]:
        return {
            r[0] for r in self.sql(
                "SELECT serial_number FROM certificates c JOIN tenants t ON t.id = c.tenant_id"
                " WHERE t.name = ?", tenant,
            )
        }
