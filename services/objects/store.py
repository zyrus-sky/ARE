"""Research objects (implementation_plan.md §5, §22.1; DECISION D3: SQLite): things the user studies, with properties
that each record where they came from, typed links between objects, and the action runs made on them.

A property is never overwritten in place: each new value is a new row, so every property has a history, and the
current value is the latest row. Provenance says who or what produced it: the user, an import (a dataset row, a Library
paper, an uploaded folder), a connector, or a block run (with its Canvas run id).
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
ROOT = _PROJECT_ROOT / "data" / "objects"
_ID = re.compile(r"^[0-9a-f]{12}$")
_NAME = re.compile(r"^[\w .:()/·-]{1,80}$")


class ObjectError(ValueError):
    pass


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def provenance(kind: str, **extra: Any) -> dict:
    if kind not in ("user", "block_run", "connector", "import"):
        raise ObjectError(f"unknown provenance {kind!r}")
    return {"kind": kind, **{k: v for k, v in extra.items() if v is not None}, "at": now()}


class ObjectStore:
    def __init__(self, root: Path = ROOT):
        self.root = root
        root.mkdir(parents=True, exist_ok=True)
        self._db = root / "objects.db"
        self._lock = threading.Lock()
        with self._conn() as c:
            c.executescript("""
                CREATE TABLE IF NOT EXISTS objects (id TEXT PRIMARY KEY, type TEXT NOT NULL, label TEXT NOT NULL,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS properties (seq INTEGER PRIMARY KEY AUTOINCREMENT, object_id TEXT NOT NULL,
                    name TEXT NOT NULL, type TEXT, value TEXT NOT NULL, provenance TEXT NOT NULL, at TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS props_by_object ON properties (object_id, name, seq);
                CREATE TABLE IF NOT EXISTS links (id TEXT PRIMARY KEY, type TEXT NOT NULL, from_id TEXT NOT NULL,
                    to_id TEXT NOT NULL, provenance TEXT NOT NULL, at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, object_id TEXT NOT NULL, node TEXT NOT NULL,
                    label TEXT NOT NULL, run_id TEXT, status TEXT NOT NULL, error TEXT, started TEXT NOT NULL,
                    finished TEXT, written TEXT);
            """)

    def _conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(self._db, timeout=30)
        c.row_factory = sqlite3.Row
        return c

    # ── objects ──
    def create(self, type_: str, label: str, properties: dict[str, Any] | None = None, prov: dict | None = None,
               types: dict[str, str] | None = None) -> dict:
        label = " ".join(str(label or "").split())[:200]
        if not label:
            raise ObjectError("give the object a name")
        oid, t = new_id(), now()
        with self._lock, self._conn() as c:
            c.execute("INSERT INTO objects VALUES (?, ?, ?, ?, ?)", (oid, type_, label, t, t))
        prov = prov or provenance("user")
        for name, value in (properties or {}).items():
            if value is not None and value != "":
                self.set_property(oid, name, value, prov, (types or {}).get(name))
        return self.get(oid)

    def _check(self, oid: str) -> None:
        if not _ID.match(oid or ""):
            raise ObjectError("not an object id")

    def get(self, oid: str) -> dict | None:
        self._check(oid)
        with self._conn() as c:
            row = c.execute("SELECT * FROM objects WHERE id = ?", (oid,)).fetchone()
            if not row:
                return None
            props = c.execute("""SELECT p.* FROM properties p JOIN (SELECT name, MAX(seq) AS seq FROM properties
                                 WHERE object_id = ? GROUP BY name) last ON p.seq = last.seq ORDER BY p.name""", (oid,)).fetchall()
            counts = dict(c.execute("SELECT name, COUNT(*) FROM properties WHERE object_id = ? GROUP BY name", (oid,)).fetchall())
        return {"id": row["id"], "type": row["type"], "label": row["label"], "created_at": row["created_at"],
                "updated_at": row["updated_at"],
                "properties": {p["name"]: {"value": json.loads(p["value"]), "type": p["type"], "provenance": json.loads(p["provenance"]),
                                           "versions": counts.get(p["name"], 1)} for p in props}}

    def list(self, type_: str | None = None, q: str = "", limit: int = 500) -> list[dict]:
        sql, args = "SELECT id FROM objects", []
        clauses = []
        if type_:
            clauses.append("type = ?")
            args.append(type_)
        if q.strip():
            clauses.append("(label LIKE ? OR id IN (SELECT object_id FROM properties WHERE value LIKE ?))")
            args += [f"%{q.strip()}%", f"%{q.strip()}%"]
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY updated_at DESC LIMIT ?"
        with self._conn() as c:
            ids = [r[0] for r in c.execute(sql, (*args, max(1, min(limit, 2000)))).fetchall()]
        return [o for i in ids if (o := self.get(i))]

    def rename(self, oid: str, label: str) -> dict:
        label = " ".join(str(label or "").split())[:200]
        if not label:
            raise ObjectError("give the object a name")
        with self._lock, self._conn() as c:
            c.execute("UPDATE objects SET label = ?, updated_at = ? WHERE id = ?", (label, now(), oid))
        return self.get(oid)

    def delete(self, oid: str) -> bool:
        self._check(oid)
        with self._lock, self._conn() as c:
            n = c.execute("DELETE FROM objects WHERE id = ?", (oid,)).rowcount
            c.execute("DELETE FROM properties WHERE object_id = ?", (oid,))
            c.execute("DELETE FROM links WHERE from_id = ? OR to_id = ?", (oid, oid))
            c.execute("DELETE FROM runs WHERE object_id = ?", (oid,))
        return bool(n)

    # ── properties ──
    def set_property(self, oid: str, name: str, value: Any, prov: dict, type_: str | None = None) -> None:
        self._check(oid)
        name = str(name).strip()
        if not _NAME.match(name):
            raise ObjectError(f"property names use letters, digits, spaces and . : ( ) / · - (got {name!r})")
        try:
            raw = json.dumps(value, default=str)
        except (TypeError, ValueError) as e:
            raise ObjectError(f"{name}: {e}") from e
        if len(raw) > 200_000:
            raise ObjectError(f"{name}: the value is too large to keep on an object")
        t = now()
        with self._lock, self._conn() as c:
            if not c.execute("SELECT 1 FROM objects WHERE id = ?", (oid,)).fetchone():
                raise ObjectError("no such object")
            c.execute("INSERT INTO properties (object_id, name, type, value, provenance, at) VALUES (?, ?, ?, ?, ?, ?)",
                      (oid, name, type_, raw, json.dumps(prov), t))
            c.execute("UPDATE objects SET updated_at = ? WHERE id = ?", (t, oid))

    def history(self, oid: str, name: str | None = None) -> list[dict]:
        """Every value a property (or every property) has had, newest first."""
        self._check(oid)
        sql = "SELECT * FROM properties WHERE object_id = ?" + (" AND name = ?" if name else "") + " ORDER BY seq DESC"
        with self._conn() as c:
            rows = c.execute(sql, (oid, name) if name else (oid,)).fetchall()
        return [{"name": r["name"], "type": r["type"], "value": json.loads(r["value"]), "provenance": json.loads(r["provenance"]),
                 "at": r["at"]} for r in rows]

    # ── links ──
    def link(self, type_: str, from_id: str, to_id: str, prov: dict) -> dict:
        self._check(from_id)
        self._check(to_id)
        if from_id == to_id:
            raise ObjectError("an object cannot link to itself")
        type_ = str(type_).strip()
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,40}", type_):
            raise ObjectError("link types are lower_case_words, e.g. located_at")
        if not (self.get(from_id) and self.get(to_id)):
            raise ObjectError("both objects must exist")
        lid, t = new_id(), now()
        with self._lock, self._conn() as c:
            c.execute("INSERT INTO links VALUES (?, ?, ?, ?, ?, ?)", (lid, type_, from_id, to_id, json.dumps(prov), t))
        return {"id": lid, "type": type_, "from": from_id, "to": to_id, "provenance": prov}

    def links(self, oid: str) -> list[dict]:
        self._check(oid)
        with self._conn() as c:
            rows = c.execute("SELECT * FROM links WHERE from_id = ? OR to_id = ? ORDER BY at", (oid, oid)).fetchall()
        return [{"id": r["id"], "type": r["type"], "from": r["from_id"], "to": r["to_id"], "provenance": json.loads(r["provenance"])}
                for r in rows]

    def unlink(self, link_id: str) -> bool:
        with self._lock, self._conn() as c:
            return bool(c.execute("DELETE FROM links WHERE id = ?", (link_id,)).rowcount)

    # ── action runs ──
    def start_run(self, oid: str, node: str, label: str) -> str:
        rid = new_id()
        with self._lock, self._conn() as c:
            c.execute("INSERT INTO runs (id, object_id, node, label, status, started) VALUES (?, ?, ?, ?, 'running', ?)",
                      (rid, oid, node, label, now()))
        return rid

    def update_run(self, rid: str, **fields: Any) -> None:
        allowed = {"run_id", "status", "error", "finished", "written"}
        sets = {k: (json.dumps(v) if k == "written" else v) for k, v in fields.items() if k in allowed}
        if not sets:
            return
        with self._lock, self._conn() as c:
            c.execute(f"UPDATE runs SET {', '.join(f'{k} = ?' for k in sets)} WHERE id = ?", (*sets.values(), rid))

    def runs(self, oid: str) -> list[dict]:
        with self._conn() as c:
            rows = c.execute("SELECT * FROM runs WHERE object_id = ? ORDER BY started DESC", (oid,)).fetchall()
        return [{**dict(r), "written": json.loads(r["written"]) if r["written"] else []} for r in rows]


_store: ObjectStore | None = None


def get_store() -> ObjectStore:
    global _store
    if _store is None:
        _store = ObjectStore()
    return _store
