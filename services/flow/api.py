"""Canvas engine API (F3): node catalog, runs, outputs, saved pipelines, export."""

from __future__ import annotations

import json
import re
import shutil
import time
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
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


CORE_CONVERTERS = ["files_from_table", "files_table"]


@router.get("/api/flow/converters")
def converters() -> list[dict]:
    """Nodes that turn one kind of port into another, for automatic insertion between mismatched ports: core
    converters plus pack tools tagged "converter"."""
    from services.packs.registry import get_registry
    ids = list(CORE_CONVERTERS)
    for pack in get_registry().packs().values():
        ids += [f"tool:{t.key}" for t in pack.tools.values() if "converter" in t.spec.tags]
    out = []
    for nid in ids:
        spec = REGISTRY.get(nid)
        if not spec or not spec.inputs or not spec.outputs or spec.version.endswith("|unbuilt"):
            continue
        src = next(p for p in spec.inputs if not p.optional)
        for dst in spec.outputs:
            out.append({"node": nid, "label": spec.label, "in_port": src.id, "out_port": dst.id,
                        "from": {"type": src.type, "data_type": src.data_type}, "to": {"type": dst.type, "data_type": dst.data_type}})
    return out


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


BROWSER_IMAGES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}


@router.get("/api/flow/outputs/{key}/file")
def output_file(key: str, name: str, port: str = "out", preview: bool = False):
    """One file of a ``files`` output. ``preview`` returns a PNG a browser can show: label maps and 16-bit or float
    images are stretched to 0-255, TIFFs are converted."""
    import io
    from fastapi.responses import FileResponse, Response
    art = _artifact(key, port)
    if art.kind != "files" or not art.path:
        raise HTTPException(400, "not a files output")
    root = Path(art.path).resolve()
    f = (root / name).resolve()
    if root not in f.parents or not f.is_file():
        raise HTTPException(404, "file not found")
    if not preview:
        return FileResponse(f, filename=f.name)
    try:
        import numpy as np
        from PIL import Image
        with Image.open(f) as im:
            arr = np.asarray(im)
        if (art.value or {}).get("data_type") == "LabelMap" and arr.ndim == 2 and np.issubdtype(arr.dtype, np.integer) \
                and 0 <= int(arr.min()) and int(arr.max()) < 65536:
            # one distinct colour per instance (0 = background stays black)
            palette = np.random.default_rng(7).integers(60, 256, size=(int(arr.max()) + 1, 3), dtype=np.uint8)
            palette[0] = 0
            arr = palette[arr]
        elif arr.dtype != np.uint8 or (arr.ndim == 2 and arr.max() < 32):   # wide types and small label values: stretch
            arr = arr.astype("float64")
            lo, hi = float(arr.min()), float(arr.max())
            arr = ((arr - lo) / (hi - lo) * 255 if hi > lo else arr * 0).astype("uint8")
        img = Image.fromarray(arr)
        img.thumbnail((1024, 1024))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
    except Exception as e:
        raise HTTPException(415, f"no preview for this file: {type(e).__name__}") from e
    return Response(buf.getvalue(), media_type="image/png")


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


# ─── uploads for the file nodes ───────────────────────────────────────────────

_UNSAFE = re.compile(r'[<>:"|?*\x00-\x1f]')


def _safe_parts(name: str) -> list[str]:
    """A browser-supplied relative path as safe folder/file names: no drive, no '..', no absolute path."""
    parts = [p.strip() for p in re.split(r"[\/]+", name or "") if p.strip() not in ("", ".", "..")]
    return [_UNSAFE.sub("_", p)[:180] for p in parts]


@router.post("/api/flow/uploads", dependencies=[Depends(require_client)])
async def upload_files(files: list[UploadFile] = File(...), paths: list[str] = Form(default=[])) -> dict:
    """Files for the File folder and Transcribe nodes, from a browser (also through a tunnel, where a path on this
    computer means nothing to the visitor). ``paths`` are the files' relative paths for a folder upload; a top
    folder they all share is dropped, so the returned folder holds the files directly."""
    from services.data.api import MAX_UPLOAD_BYTES
    rels = [_safe_parts(paths[k] if k < len(paths) and paths[k] else (f.filename or "")) for k, f in enumerate(files)]
    rels = [r if r else [f"file{k}"] for k, r in enumerate(rels)]
    if len(rels) > 1 and all(len(r) > 1 for r in rels) and len({r[0] for r in rels}) == 1:
        rels = [r[1:] for r in rels]
    folder = engine.ROOT / "uploads" / new_id()
    folder.mkdir(parents=True)
    total = 0
    try:
        for f, rel in zip(files, rels):
            dest = folder.joinpath(*rel)
            if folder.resolve() not in dest.resolve().parents:
                raise HTTPException(400, "bad file name")
            dest.parent.mkdir(parents=True, exist_ok=True)
            with open(dest, "wb") as out:
                while chunk := await f.read(1 << 20):
                    total += len(chunk)
                    if total > MAX_UPLOAD_BYTES:
                        raise HTTPException(413, f"the upload is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB")
                    out.write(chunk)
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return {"folder": str(folder.resolve()), "files": len(files), "bytes": total}


# ─── pipeline outputs for the Globe ───────────────────────────────────────────

_LAT = {"lat", "latitude"}
_LON = {"lon", "lng", "long", "longitude"}


@router.get("/api/flow/geo-outputs")
def geo_outputs(limit: int = 30) -> list[dict]:
    """Tables from recent runs that have latitude and longitude columns, newest first (one entry per output), so the
    Globe can show a pipeline's result as a layer. Runs are kept in memory, so this lists this session's runs."""
    seen: set[tuple[str, str]] = set()
    out: list[dict] = []
    for run in engine.recent_runs():
        labels = {n["id"]: (n.get("data") or {}).get("label") or n.get("type") for n in run.graph.get("nodes") or []}
        for nid, st in run.states.items():
            if st.status not in ("done", "cached") or not st.key:
                continue
            for port, summ in (st.outputs or {}).items():
                if summ.get("kind") != "table" or (st.key, port) in seen:
                    continue
                cols = [c.get("name", "") for c in summ.get("columns") or []]
                lat = next((c for c in cols if c.lower() in _LAT), None)
                lon = next((c for c in cols if c.lower() in _LON), None)
                if not (lat and lon):
                    continue
                seen.add((st.key, port))
                out.append({"key": st.key, "port": port, "label": str(labels.get(nid, nid)), "run_id": run.id,
                            "source": run.source, "finished": run.finished, "rows": summ.get("rows"),
                            "columns": summ.get("columns") or [], "lat": lat, "lon": lon})
    return out[: max(1, min(limit, 100))]
