"""Persistent simulated-order ledger, separate from the inventory database."""
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path


class StateStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS state (scope TEXT, key TEXT, value TEXT NOT NULL, PRIMARY KEY(scope,key))")

    @contextmanager
    def _connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        try:
            with db:
                yield db
        finally:
            db.close()

    def get(self, scope: str, key: str):
        with self._connect() as db:
            row = db.execute("SELECT value FROM state WHERE scope=? AND key=?", (scope, key)).fetchone()
            return json.loads(row[0]) if row else None

    def put(self, scope: str, key: str, value: dict):
        with self._connect() as db:
            db.execute("INSERT INTO state(scope,key,value) VALUES(?,?,?) ON CONFLICT(scope,key) DO UPDATE SET value=excluded.value",
                       (scope, key, json.dumps(value)))

    def values(self, scope: str):
        with self._connect() as db:
            return [json.loads(row[0]) for row in db.execute("SELECT value FROM state WHERE scope=?", (scope,))]
