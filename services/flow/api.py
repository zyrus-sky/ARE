"""Canvas engine API (F3): node catalog, runs, outputs, saved pipelines, export."""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from services.common.are_types import DatasetInfo, DatasetSource, QueryResult
from services.data import engine as data_engine
from services.data.api import get_catalog, require_client
from services.data.catalog import new_id
from services.flow import engine
from services.flow.core import REGISTRY

router = APIRouter(tags=["flow"])
PIPELINES = engine.ROOT / "pipelines"


@router.get("/api/flow/nodes")
def catalog() -> list[dict]:
    return [s.meta() for s in REGISTRY.values()]


class RunRequest(BaseModel):
    graph: dict
    target: str | None = None
    use_cache: bool = True


@router.post("/api/flow/runs", dependencies=[Depends(require_client)])
def start_run(req: RunRequest) -> dict:
    return engine.start(req.graph, req.target, req.use_cache).to_dict()


@router.get("/api/flow/runs/{run_id}")
def get_run(run_id: str) -> dict:
    run = engine.get_run(run_id)
    if not run:
        raise HTTPException(404, "run not found (runs are kept in memory until the backend restarts)")
    return run.to_dict()


@router.post("/api/flow/runs/{run_id}/cancel", dependencies=[Depends(require_client)])
def cancel_run(run_id: str) -> dict:
    run = engine.get_run(run_id)
    if not run:
        raise HTTPException(404, "run not found")
    run.cancel.set()
    return {"cancelled": run_id}


def _artifact(key: str, port: str):
    if not key.isalnum():
        raise HTTPException(400, "invalid key")
    try:
        return engine.load_output(key, port)
    except KeyError as e:
        raise HTTPException(404, "output not found: run the pipeline again") from e


@router.get("/api/flow/outputs/{key}")
def output(key: str, port: str = "out", limit: int = 100, offset: int = 0) -> dict:
    art = _artifact(key, port)
    if art.kind != "table":
        return {"kind": art.kind, "value": art.value}
    con = data_engine.connect()
    try:
        src = data_engine.parquet_source(Path(art.path))
        t0 = time.perf_counter()
        cols, rows = data_engine.fetch_rows(con, f"SELECT * FROM {src} LIMIT {max(0, min(limit, 5000))} OFFSET {max(0, offset)}")
    finally:
        con.close()
    return {"kind": "table", "table": QueryResult(columns=cols, rows=rows, total=art.rows, truncated=offset + len(rows) < (art.rows or 0),
                                                 sql="", elapsed_ms=round((time.perf_counter() - t0) * 1000, 1)).model_dump()}


class SaveOutput(BaseModel):
    port: str = "out"
    name: str


@router.post("/api/flow/outputs/{key}/save-dataset", dependencies=[Depends(require_client)])
def save_output(key: str, req: SaveOutput) -> DatasetInfo:
    from services.data import ingest
    art = _artifact(key, req.port)
    if art.kind != "table":
        raise HTTPException(400, "only table outputs can be saved as datasets")
    cat = get_catalog()
    ds_id = new_id()
    cat.dir_for(ds_id).mkdir(parents=True, exist_ok=True)
    shutil.copy2(art.path, cat.parquet_path(ds_id))
    return ingest.finalize(cat, ds_id, name=req.name.strip() or "Canvas output", kind="derived", fmt="derived",
                           description="Saved from a canvas node output", source=DatasetSource(kind="derived", query_spec={"flow_output": key}))


class SchemaRequest(BaseModel):
    graph: dict
    node_id: str


@router.post("/api/flow/schema", dependencies=[Depends(require_client)])
def input_schemas(req: SchemaRequest) -> dict:
    """Columns arriving at each input port of a node (runs its upstream nodes, using the cache)."""
    try:
        nodes, edges = engine.parse(req.graph)
    except engine.GraphError as e:
        raise HTTPException(400, str(e)) from e
    incoming = [e for e in edges if e["target"] == req.node_id]
    out: dict[str, list] = {}
    states: dict[str, dict] = {}
    for e in incoming:
        run = engine.Run(id="schema", graph=req.graph, target=e["source"])
        engine.execute(run)
        st = run.states.get(e["source"])
        states[e["targetHandle"]] = {"status": st.status if st else "missing", "error": st.error if st else None}
        if st and st.outputs.get(e["sourceHandle"]):
            out[e["targetHandle"]] = st.outputs[e["sourceHandle"]].get("columns") or []
    return {"columns": out, "states": states}


# ─── saved pipelines ──────────────────────────────────────────────────────────

class Pipeline(BaseModel):
    id: str = ""
    name: str
    description: str = ""
    graph: dict
    updated_at: str = ""


def _pipe_path(pid: str) -> Path:
    if not pid.isalnum():
        raise HTTPException(400, "invalid pipeline id")
    return PIPELINES / f"{pid}.json"


@router.get("/api/flow/pipelines")
def list_pipelines() -> list[dict]:
    PIPELINES.mkdir(parents=True, exist_ok=True)
    items = []
    for f in sorted(PIPELINES.glob("*.json"), key=lambda f: f.stat().st_mtime, reverse=True):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            items.append({"id": d["id"], "name": d["name"], "description": d.get("description", ""), "updated_at": d.get("updated_at", ""),
                          "nodes": len(d["graph"].get("nodes") or [])})
        except (ValueError, KeyError):
            continue
    return items


@router.get("/api/flow/pipelines/{pid}")
def get_pipeline(pid: str) -> Pipeline:
    p = _pipe_path(pid)
    if not p.is_file():
        raise HTTPException(404, "pipeline not found")
    return Pipeline.model_validate_json(p.read_text(encoding="utf-8"))


@router.post("/api/flow/pipelines", dependencies=[Depends(require_client)])
def save_pipeline(p: Pipeline) -> Pipeline:
    from services.data.catalog import now
    if not p.name.strip():
        raise HTTPException(400, "pipeline name cannot be empty")
    p = p.model_copy(update={"id": p.id or new_id(), "updated_at": now()})
    PIPELINES.mkdir(parents=True, exist_ok=True)
    _pipe_path(p.id).write_text(p.model_dump_json(indent=2), encoding="utf-8")
    return p


@router.delete("/api/flow/pipelines/{pid}", dependencies=[Depends(require_client)])
def delete_pipeline(pid: str) -> dict:
    p = _pipe_path(pid)
    if not p.is_file():
        raise HTTPException(404, "pipeline not found")
    p.unlink()
    return {"deleted": pid}


# ─── export ───────────────────────────────────────────────────────────────────

class ExportRequest(BaseModel):
    graph: dict
    name: str = "pipeline"
    run_id: str | None = None


@router.post("/api/flow/export", response_class=PlainTextResponse)
def export(req: ExportRequest) -> str:
    """A Python script that re-runs this exact graph with ARE's engine and writes every node output to a folder,
    followed by the SQL each node ran in the last run (for reading and reuse)."""
    from services.flow.export import script
    run = engine.get_run(req.run_id) if req.run_id else None
    return script(req.graph, req.name, run)
