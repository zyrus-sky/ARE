"""Dataset catalog: one SQLite table of metadata; each dataset's rows live in its own Parquet file.

Every ingest (upload, local file, URL, database table, pipeline output) is materialised to
``<root>/<id>/data.parquet`` so queries are fast and uniform; the original source is remembered for refresh.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from services.common.are_types import DatasetInfo

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ROOT = _PROJECT_ROOT / "data" / "datasets"


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id() -> str:
    return uuid.uuid4().hex[:12]


class Catalog:
    def __init__(self, root: Path = DEFAULT_ROOT):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self._db = self.root / "catalog.db"
        self._lock = threading.Lock()
        with self._conn() as c:
            c.execute("CREATE TABLE IF NOT EXISTS datasets (id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL,"
                      " updated_at TEXT NOT NULL, info TEXT NOT NULL)")

    def _conn(self) -> sqlite3.Connection:
        return sqlite3.connect(self._db, timeout=30)

    # ─── storage paths ───
    def dir_for(self, dataset_id: str) -> Path:
        if not dataset_id.isalnum():
            raise ValueError("invalid dataset id")
        return self.root / dataset_id

    def parquet_path(self, dataset_id: str) -> Path:
        return self.dir_for(dataset_id) / "data.parquet"

    # ─── CRUD ───
    def put(self, info: DatasetInfo) -> DatasetInfo:
        with self._lock, self._conn() as c:
            c.execute("INSERT OR REPLACE INTO datasets (id, name, kind, updated_at, info) VALUES (?, ?, ?, ?, ?)",
                      (info.id, info.name, info.kind, info.updated_at, info.model_dump_json()))
        return info

    def get(self, dataset_id: str) -> DatasetInfo | None:
        if not dataset_id or not dataset_id.isalnum():
            return None
        with self._conn() as c:
            row = c.execute("SELECT info FROM datasets WHERE id = ?", (dataset_id,)).fetchone()
        return DatasetInfo.model_validate_json(row[0]) if row else None

    def find(self, ref: str) -> DatasetInfo | None:
        """By id, else by exact (case-insensitive) name — for older callers that pass names."""
        if found := self.get(ref):
            return found
        with self._conn() as c:
            row = c.execute("SELECT info FROM datasets WHERE lower(name) = lower(?) ORDER BY updated_at DESC LIMIT 1",
                            (ref,)).fetchone()
        return DatasetInfo.model_validate_json(row[0]) if row else None

    def list(self, q: str = "", kind: str | None = None, tag: str | None = None) -> list[DatasetInfo]:
        with self._conn() as c:
            rows = c.execute("SELECT info FROM datasets ORDER BY updated_at DESC").fetchall()
        out = [DatasetInfo.model_validate_json(r[0]) for r in rows]
        if kind:
            out = [d for d in out if d.kind == kind]
        if tag:
            out = [d for d in out if tag in d.tags]
        if q:
            ql = q.lower()
            out = [d for d in out if ql in d.name.lower() or ql in d.description.lower()
                   or any(ql in c.name.lower() for c in d.columns) or any(ql in t.lower() for t in d.tags)]
        return out

    def delete(self, dataset_id: str) -> bool:
        info = self.get(dataset_id)
        if not info:
            return False
        with self._lock, self._conn() as c:
            c.execute("DELETE FROM datasets WHERE id = ?", (dataset_id,))
        shutil.rmtree(self.dir_for(dataset_id), ignore_errors=True)
        return True

    def stats(self) -> dict:
        items = self.list()
        return {"datasets": len(items), "rows": sum(d.row_count for d in items), "bytes": sum(d.size_bytes for d in items)}


def dumps(obj) -> str:
    return json.dumps(obj, default=str)
