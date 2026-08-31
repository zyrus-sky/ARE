"""Dataflow canvas engine (F3): node specs, artefacts passed between nodes, and the per-node run context.

A node declares typed ports and parameters (the UI builds its forms from them) and a ``run`` function. Tables travel
between nodes as Parquet files; models as joblib files; text, JSON, charts and reports as values. SQL-backed nodes
record the queries they ran, which the pipeline export lists next to the reproducible run script.
"""

from __future__ import annotations

import json
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Literal

import duckdb

from services.data import engine as data_engine
from services.data.expr import quote_str

PortType = Literal["table", "model", "text", "json", "chart", "report", "any"]
ParamType = Literal["string", "text", "number", "integer", "boolean", "select", "column", "columns", "dataset",
                    "expression", "code", "json", "conditions", "aggregations", "mapping"]


class NodeError(Exception):
    """A user-facing failure of one node (bad parameter, missing column, …)."""


class Cancelled(Exception):
    pass


@dataclass
class Port:
    id: str
    label: str
    type: PortType = "table"
    optional: bool = False


@dataclass
class Param:
    key: str
    label: str
    type: ParamType = "string"
    default: Any = None
    options: list[Any] | None = None   # for select: values (or [value, label] pairs)
    required: bool = False
    help: str = ""
    port: str = "in"                    # column pickers list the columns of this input port


@dataclass
class NodeSpec:
    id: str
    label: str
    category: str
    description: str
    inputs: list[Port]
    outputs: list[Port]
    params: list[Param]
    run: Callable[["Ctx", dict[str, "Artifact"], dict[str, Any]], dict[str, "Artifact"]]
    icon: str = "◆"

    def meta(self) -> dict:
        d = asdict(self)
        d.pop("run")
        return d


REGISTRY: dict[str, NodeSpec] = {}


def node(id: str, label: str, category: str, description: str, *, inputs: list[Port], outputs: list[Port],
         params: list[Param] | None = None, icon: str = "◆"):
    def wrap(fn):
        if id in REGISTRY:
            raise ValueError(f"duplicate node id {id}")
        REGISTRY[id] = NodeSpec(id, label, category, description, inputs, outputs, params or [], fn, icon)
        return fn
    return wrap


@dataclass
class Artifact:
    kind: PortType
    path: str | None = None            # table: .parquet; model: .joblib
    value: Any = None                   # text / json / chart / report / model metadata
    columns: list[dict] = field(default_factory=list)
    rows: int | None = None

    def summary(self) -> dict:
        return {"kind": self.kind, "columns": self.columns, "rows": self.rows,
                "value": self.value if self.kind in ("text", "json", "chart", "report", "model") else None}

    def to_json(self) -> dict:
        return {"kind": self.kind, "path": self.path, "value": self.value, "columns": self.columns, "rows": self.rows}

    @staticmethod
    def from_json(d: dict) -> "Artifact":
        return Artifact(**d)


class Ctx:
    """What a node's run function gets: where to write outputs, DuckDB, logging and cancellation."""

    def __init__(self, out_dir: Path, node_id: str, cancel: threading.Event | None = None):
        self.out_dir = out_dir
        self.node_id = node_id
        self.cancel = cancel or threading.Event()
        self.logs: list[str] = []
        self.queries: list[str] = []   # SQL this node ran (input/output files as read_parquet(...))
        self._n = 0
        out_dir.mkdir(parents=True, exist_ok=True)

    def log(self, msg: str) -> None:
        self.logs.append(msg)

    def check(self) -> None:
        if self.cancel.is_set():
            raise Cancelled()

    def new_path(self, suffix: str = ".parquet") -> Path:
        self._n += 1
        return self.out_dir / f"out{self._n}{suffix}"

    # ─── tables ───
    @staticmethod
    def source(art: Artifact) -> str:
        if art.kind != "table" or not art.path:
            raise NodeError("expected a table on this input")
        return data_engine.parquet_source(Path(art.path))

    def con(self) -> duckdb.DuckDBPyConnection:
        return data_engine.connect()

    def sql_table(self, sql: str, params: list | None = None) -> Artifact:
        """Run a SELECT and store its result as this node's table output."""
        self.check()
        out = self.new_path()
        self.queries.append(sql)
        con = self.con()
        try:
            try:
                con.execute(f"COPY ({sql}) TO {quote_str(str(out))} (FORMAT parquet, COMPRESSION zstd)", params or [])
            except duckdb.Error as e:
                raise NodeError(str(e).splitlines()[0][:400]) from e
        finally:
            con.close()
        return self.describe(out)

    def describe(self, path: Path) -> Artifact:
        con = self.con()
        try:
            src = data_engine.parquet_source(path)
            cols = [{"name": c.name, "type": c.type, "role": c.role} for c in data_engine.columns_of(con, src)]
            n = con.execute(f"SELECT count(*) FROM {src}").fetchone()[0]
        finally:
            con.close()
        return Artifact(kind="table", path=str(path), columns=cols, rows=int(n))

    def df(self, art: Artifact, limit: int | None = None):
        con = self.con()
        try:
            return con.execute(f"SELECT * FROM {self.source(art)}" + (f" LIMIT {int(limit)}" if limit else "")).df()
        finally:
            con.close()

    def write_df(self, df) -> Artifact:
        self.check()
        out = self.new_path()
        df = df.copy()
        df.columns = [str(c) for c in df.columns]
        con = self.con()
        try:
            con.register("frame", df)
            con.execute(f"COPY (SELECT * FROM frame) TO {quote_str(str(out))} (FORMAT parquet, COMPRESSION zstd)")
        finally:
            con.close()
        return self.describe(out)

    def columns(self, art: Artifact) -> list[str]:
        return [c["name"] for c in art.columns]

    def require_columns(self, art: Artifact, names: list[str] | str | None, what: str = "column") -> list[str]:
        names = [names] if isinstance(names, str) else list(names or [])
        have = set(self.columns(art))
        missing = [n for n in names if n not in have]
        if missing:
            raise NodeError(f"{what} not found in the input: {', '.join(missing)}")
        return names


def as_json(v: Any) -> str:
    return json.dumps(v, default=str)
