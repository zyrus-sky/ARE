"""Research objects API (/api/objects; implementation_plan.md §22.1): objects, their properties and history, links,
actions, and objects made from what is already in ARE (a dataset row, a Library paper, an uploaded folder)."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from services.data.api import require_client
from services.objects import actions, types as T
from services.objects.store import ROOT, ObjectError, get_store, provenance

router = APIRouter(prefix="/api/objects", tags=["objects"])
MAX_ROWS = 200


def _err(e: Exception) -> HTTPException:
    return HTTPException(400, str(e))


def _obj(oid: str) -> dict:
    try:
        o = get_store().get(oid)
    except ObjectError as e:
        raise _err(e) from e
    if not o:
        raise HTTPException(404, "object not found")
    return o


def _typed(type_: str, props: dict[str, Any]) -> tuple[dict, dict]:
    """Values and types from {name: value} or {name: {"value": …, "type": …}}."""
    values, types = {}, {}
    for name, v in props.items():
        if isinstance(v, dict) and "value" in v:
            values[name], types[name] = v["value"], v.get("type") or T.property_type(type_, name, v["value"])
        else:
            values[name], types[name] = v, T.property_type(type_, name, v)
    return values, types


@router.get("/types")
def object_types() -> list[dict]:
    return T.type_defs()


@router.get("")
def list_objects(type: str | None = None, q: str = "") -> list[dict]:
    return get_store().list(type, q)


class NewObject(BaseModel):
    type: str
    label: str
    properties: dict[str, Any] = Field(default_factory=dict)


@router.post("", dependencies=[Depends(require_client)])
def create(req: NewObject) -> dict:
    values, types = _typed(req.type, req.properties)
    try:
        return get_store().create(req.type, req.label, values, provenance("user"), types)
    except ObjectError as e:
        raise _err(e) from e


@router.get("/{oid}")
def detail(oid: str) -> dict:
    o = _obj(oid)
    store = get_store()
    links = []
    for ln in store.links(oid):
        other = store.get(ln["to"] if ln["from"] == oid else ln["from"])
        links.append({**ln, "direction": "out" if ln["from"] == oid else "in",
                      "other": {"id": other["id"], "label": other["label"], "type": other["type"]} if other else None})
    return {**o, "links": links, "runs": actions.runs(oid), "actions": actions.actions_for(o)}


class Edit(BaseModel):
    label: str | None = None
    properties: dict[str, Any] = Field(default_factory=dict)


@router.patch("/{oid}", dependencies=[Depends(require_client)])
def edit(oid: str, req: Edit) -> dict:
    o = _obj(oid)
    store = get_store()
    try:
        if req.label is not None and req.label != o["label"]:
            store.rename(oid, req.label)
        values, types = _typed(o["type"], req.properties)
        for name, value in values.items():
            store.set_property(oid, name, value, provenance("user"), types[name])
    except ObjectError as e:
        raise _err(e) from e
    return detail(oid)


@router.delete("/{oid}", dependencies=[Depends(require_client)])
def delete(oid: str) -> dict:
    _obj(oid)
    get_store().delete(oid)
    shutil.rmtree(ROOT / "files" / oid, ignore_errors=True)
    return {"deleted": oid}


@router.get("/{oid}/history")
def history(oid: str, name: str | None = None) -> list[dict]:
    _obj(oid)
    return get_store().history(oid, name)


class NewLink(BaseModel):
    type: str
    to: str


@router.post("/{oid}/links", dependencies=[Depends(require_client)])
def link(oid: str, req: NewLink) -> dict:
    try:
        return get_store().link(req.type, oid, req.to, provenance("user"))
    except ObjectError as e:
        raise _err(e) from e


@router.delete("/links/{link_id}", dependencies=[Depends(require_client)])
def unlink(link_id: str) -> dict:
    if not get_store().unlink(link_id):
        raise HTTPException(404, "link not found")
    return {"deleted": link_id}


class RunAction(BaseModel):
    node: str
    params: dict[str, Any] = Field(default_factory=dict)     # the block's or tool's settings (its defaults otherwise)


@router.post("/{oid}/actions", dependencies=[Depends(require_client)])
def run(oid: str, req: RunAction) -> dict:
    _obj(oid)
    if req.node.startswith("block:"):          # a paper block runs in the container sandbox
        from services.blocks import verify
        from services.sandbox.container.runtime import DockerCLI
        if not DockerCLI().available():
            raise HTTPException(503, verify.NO_ENGINE)
    try:
        return {"run": actions.run_action(oid, req.node, params=req.params)}
    except ObjectError as e:
        raise _err(e) from e


# ─── an object's files (the lenses read scans, outlines and structures from here) ─

def _folder(oid: str, prop: str) -> Path:
    """The folder a data-typed property points to; only folders inside the object's own files are served."""
    o = _obj(oid)
    p = o["properties"].get(prop)
    if not p or not isinstance(p.get("value"), str):
        raise HTTPException(404, "no such property")
    root = (ROOT / "files" / oid).resolve()
    folder = Path(p["value"]).resolve()
    if root not in folder.parents and folder != root or not folder.is_dir():
        raise HTTPException(404, "this property has no files kept with the object")
    return folder


@router.get("/{oid}/files/{prop}")
def files(oid: str, prop: str) -> list[dict]:
    folder = _folder(oid, prop)
    return [{"name": str(f.relative_to(folder)).replace("\\", "/"), "bytes": f.stat().st_size}
            for f in sorted(folder.rglob("*")) if f.is_file()][:2000]


@router.get("/{oid}/files/{prop}/{name:path}")
def file(oid: str, prop: str, name: str):
    from fastapi.responses import FileResponse
    folder = _folder(oid, prop)
    f = (folder / name).resolve()
    if folder not in f.parents or not f.is_file():
        raise HTTPException(404, "file not found")
    return FileResponse(f, filename=f.name)


# ─── rasters on the globe (Index / Change over a site) ────────────────────────

def _raster(oid: str, prop: str, name: str) -> Path:
    folder = _folder(oid, prop)
    f = (folder / name).resolve()
    if folder not in f.parents or not f.is_file() or f.suffix.lower() not in (".tif", ".tiff"):
        raise HTTPException(404, "raster not found")
    return f


@router.get("/{oid}/rasters")
def rasters(oid: str) -> list[dict]:
    """Every GeoTIFF kept in the object's Raster properties, described for the Globe lens; newest property first."""
    from services.objects import rasters as R
    o = _obj(oid)
    props = sorted(((n, p) for n, p in o["properties"].items() if p.get("type") == "Raster"),
                   key=lambda np_: (np_[1].get("provenance") or {}).get("at") or "", reverse=True)
    out = []
    for name, _ in props:
        try:
            folder = _folder(oid, name)
        except HTTPException:
            continue
        for f in sorted(folder.rglob("*.tif"))[:200]:
            try:
                out.append({"property": name, "name": str(f.relative_to(folder)).replace("\\", "/"), **R.describe(f)})
            except Exception:              # not a readable GeoTIFF: left out
                continue
    return out


@router.get("/{oid}/raster/{prop}/{name:path}")
def raster_png(oid: str, prop: str, name: str):
    from fastapi.responses import Response

    from services.objects import rasters as R
    return Response(R.render_png(_raster(oid, prop, name)), media_type="image/png")


# ─── objects from what is already in ARE ──────────────────────────────────────

class FromDataset(BaseModel):
    dataset_id: str
    type: str
    label_field: str | None = None
    rows: list[int] = Field(default_factory=list)      # 0-based, in the dataset's order; empty: every row (≤ MAX_ROWS)


@router.post("/from-dataset", dependencies=[Depends(require_client)])
def from_dataset(req: FromDataset) -> list[dict]:
    """One object per chosen row; its columns become properties (latitude/longitude columns become lat and lon)."""
    from services.common.are_types import QuerySpec
    from services.data import query
    from services.data.api import _dataset, get_catalog
    info = _dataset(req.dataset_id)
    rows = sorted(set(req.rows))[:MAX_ROWS] or list(range(min(info.row_count, MAX_ROWS)))
    if any(r < 0 or r >= info.row_count for r in rows):
        raise HTTPException(400, f"rows must be between 0 and {info.row_count - 1}")
    result = query.run_query(QuerySpec(dataset_id=info.id, limit=max(rows) + 1), info, get_catalog().parquet_path(info.id))
    geo = {info.geo.lat: "lat", info.geo.lon: "lon"} if info.geo else {}
    label_field = req.label_field or next((c.name for c in info.columns if c.role == "dimension"), None)
    made, store = [], get_store()
    for r in rows:
        if r >= len(result.rows):
            break
        row = result.rows[r]
        values = {name: v for k, v in row.items() if v is not None and (name := _clean(geo.get(k, k)))}
        label = str(row.get(label_field) or f"{info.name} row {r + 1}") if label_field else f"{info.name} row {r + 1}"
        types = {k: T.property_type(req.type, k, v) for k, v in values.items()}
        try:
            made.append(store.create(req.type, label, values, provenance("import", source=f"dataset {info.name} ({info.id}), row {r + 1}"), types))
        except ObjectError as e:
            raise _err(e) from e
    return made


def _clean(name: str) -> str:
    import re
    return re.sub(r"\s+", " ", re.sub(r"[^\w .:()/·-]", "", str(name))).strip()[:80]


class FromPaper(BaseModel):
    intake_job_id: str


@router.post("/from-paper", dependencies=[Depends(require_client)])
def from_paper(req: FromPaper) -> dict:
    """A Document from a Library paper: its title, year, identifiers and code repository."""
    from services.intake.jobs import get_store as intake
    job = intake().get(req.intake_job_id)
    paper = job.readiness.paper if job and job.readiness else None
    if not paper or not paper.title:
        raise HTTPException(404, "no paper with a title for that Library item")
    repo = job.readiness.code.items[0].url if job.readiness.code.items else None
    values = {"title": paper.title, "year": paper.year, "doi": paper.doi, "arxiv": paper.arxiv_id,
              "url": f"https://arxiv.org/abs/{paper.arxiv_id}" if paper.arxiv_id else (f"https://doi.org/{paper.doi}" if paper.doi else None),
              "code": repo}
    values = {k: v for k, v in values.items() if v}
    return get_store().create("Document", paper.title[:200], values, provenance("import", source=f"Library paper {job.id}"),
                              {k: T.property_type("Document", k, v) for k, v in values.items()})


class FromFolder(BaseModel):
    folder: str                       # uploaded to ARE (/api/flow/uploads)
    type: str = ""
    label: str = ""
    property: str
    data_type: str
    object_id: str | None = None      # add the files to this object instead of making a new one


@router.post("/from-folder", dependencies=[Depends(require_client)])
def from_folder(req: FromFolder) -> dict:
    """An object whose data is an uploaded folder (scans, images, outlines…), copied into the object's own files."""
    from services.blocks import adapter
    from services.flow import engine
    if req.data_type not in adapter.FILE_TYPES:
        raise HTTPException(400, f"data type must be one of {', '.join(sorted(adapter.FILE_TYPES))}")
    root = (engine.ROOT / "uploads").resolve()
    src = Path(req.folder).resolve()
    if root not in src.parents or not src.is_dir():
        raise HTTPException(400, "use a folder uploaded to ARE")
    store = get_store()
    try:
        o = _obj(req.object_id) if req.object_id else store.create(req.type, req.label)
        dest = ROOT / "files" / o["id"] / "import" / _clean(req.property).replace(" ", "_")
        if dest.exists():                       # the same property again: a new folder, the earlier value stays in history
            dest = dest.with_name(f"{dest.name}-{len(list(dest.parent.glob(dest.name + '*')))}")
        shutil.copytree(src, dest)
        store.set_property(o["id"], _clean(req.property), str(dest), provenance("import", source="uploaded folder"), req.data_type)
    except ObjectError as e:
        raise _err(e) from e
    return store.get(o["id"])
