import json
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from .errors import Failure
from .models import ErrorView, JobView, Result


class Store:
    def __init__(self, path: str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as c:
            c.executescript("""
              PRAGMA journal_mode=WAL;
              CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, owner TEXT NOT NULL, ikey TEXT NOT NULL, digest TEXT NOT NULL,
                request_id TEXT NOT NULL, state TEXT NOT NULL, stage TEXT NOT NULL,
                created REAL NOT NULL, result TEXT, error TEXT, UNIQUE(owner, ikey)
              );
              CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, expires REAL NOT NULL, payload TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS budget (day TEXT PRIMARY KEY, count INTEGER NOT NULL);
            """)

    @contextmanager
    def db(self):
        conn = sqlite3.connect(self.path, timeout=3)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def ready(self):
        with self.db() as c:
            return c.execute("SELECT count(*) FROM jobs").fetchone()[0] >= 0

    def recover(self):
        with self.db() as c:
            c.execute("UPDATE jobs SET state='cancelled', stage='restart' WHERE state IN ('queued','running')")

    @staticmethod
    def view(row):
        return JobView(id=row["id"], request_id=row["request_id"], state=row["state"],
                       stage=row["stage"], created_at=row["created"],
                       result=Result.model_validate_json(row["result"]) if row["result"] else None,
                       error=ErrorView.model_validate_json(row["error"]) if row["error"] else None)

    def get(self, owner, job_id):
        with self.db() as c:
            row = c.execute("SELECT * FROM jobs WHERE id=? AND owner=?", (job_id, owner)).fetchone()
        if not row:
            raise Failure("not_found")
        return self.view(row)

    def list(self, owner):
        with self.db() as c:
            rows = c.execute("SELECT * FROM jobs WHERE owner=? ORDER BY created DESC LIMIT 20", (owner,)).fetchall()
        return [self.view(row) for row in rows]

    def create(self, owner, ikey, digest, request_id, per_minute, concurrent):
        with self.db() as c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT * FROM jobs WHERE owner=? AND ikey=?", (owner, ikey)).fetchone()
            if row:
                if row["digest"] != digest:
                    raise Failure("conflict")
                return self.view(row), False
            now = time.time()
            times = c.execute("SELECT created FROM jobs WHERE owner=? AND created>?", (owner, now-60)).fetchall()
            if len(times) >= per_minute:
                raise Failure("rate_limit", max(1, int(min(x[0] for x in times)+61-now)))
            if c.execute("SELECT count(*) FROM jobs WHERE state IN ('queued','running')").fetchone()[0] >= concurrent:
                raise Failure("busy", 1)
            job_id = uuid4().hex
            c.execute("INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?,NULL,NULL)",
                      (job_id, owner, ikey, digest, request_id, "queued", "queued", now))
            return JobView(id=job_id, request_id=request_id, state="queued", stage="queued", created_at=now), True

    def transition(self, job_id, state, stage, result=None, error=None):
        with self.db() as c:
            c.execute("""UPDATE jobs SET state=?, stage=?, result=?, error=? WHERE id=?
                         AND state IN ('queued','running')""",
                      (state, stage, result.model_dump_json() if result else None,
                       error.model_dump_json() if error else None, job_id))

    def cache_get(self, key):
        with self.db() as c:
            row = c.execute("SELECT payload FROM cache WHERE key=? AND expires>?", (key,time.time())).fetchone()
        return Result.model_validate_json(row[0]) if row else None

    def cache_put(self, key, ttl, result):
        with self.db() as c:
            now = time.time()
            c.execute("DELETE FROM cache WHERE expires<=?", (now,))
            c.execute("INSERT OR REPLACE INTO cache VALUES (?,?,?)", (key, now+ttl, result.model_dump_json()))

    def reserve(self, limit):
        day = datetime.now(timezone.utc).date().isoformat()
        with self.db() as c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT count FROM budget WHERE day=?", (day,)).fetchone()
            if row and row[0] >= limit:
                raise Failure("budget")
            c.execute("INSERT INTO budget VALUES (?,1) ON CONFLICT(day) DO UPDATE SET count=count+1", (day,))
