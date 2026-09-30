"""Dataset API (F1): catalog, ingest, profile, preview, query, export.

Mutating endpoints require an ``X-ARE-Client`` header: a custom header forces a CORS preflight, so other web
pages open in the user's browser cannot trigger imports or deletions on this local server.
"""

from __future__ import annotations

import io
import os
import shutil
import tempfile
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from services.common.are_types import DatasetInfo, DatasetSource, QueryResult, QuerySpec
from services.data import engine, ingest, query
from services.data.catalog import Catalog
from services.data.expr import quote_str
from services.data.samples import load_samples

router = APIRouter(tags=["datasets"])
MAX_UPLOAD_BYTES = int(os.environ.get("ARE_MAX_UPLOAD_MB", "2048")) * 1024 * 1024
MAX_DB_TABLES = 50                     # tables imported from one uploaded database file
_catalog: Catalog | None = None


def get_catalog() -> Catalog:
    global _catalog
    if _catalog is None:
        _catalog = Catalog()
    return _catalog


def require_client(x_are_client: str | None = Header(default=None)) -> None:
    if not x_are_client:
        raise HTTPException(403, "missing X-ARE-Client header")


def _dataset(dataset_id: str) -> DatasetInfo:
    info = get_catalog().get(dataset_id)
    if not info:
        raise HTTPException(404, "dataset not found")
    return info


def _bad(e: Exception) -> HTTPException:
    return HTTPException(400, str(e))


# ─── catalog ──────────────────────────────────────────────────────────────────

@router.get("/api/datasets")
def list_datasets(q: str = "", kind: str | None = None, tag: str | None = None, with_profile: bool = False) -> list[DatasetInfo]:
    items = get_catalog().list(q=q, kind=kind, tag=tag)
    return items if with_profile else [d.model_copy(update={"profile": None}) for d in items]


@router.get("/api/datasets/stats")
def catalog_stats() -> dict:
    return get_catalog().stats()


@router.get("/api/datasets/{dataset_id}")
def get_dataset(dataset_id: str) -> DatasetInfo:
    return _dataset(dataset_id)


class DatasetPatch(BaseModel):
    name: str | None = None
    description: str | None = None
    tags: list[str] | None = None


@router.patch("/api/datasets/{dataset_id}", dependencies=[Depends(require_client)])
def update_dataset(dataset_id: str, patch: DatasetPatch) -> DatasetInfo:
    info = _dataset(dataset_id)
    changes = {k: v for k, v in patch.model_dump().items() if v is not None}
    if "name" in changes and not changes["name"].strip():
        raise HTTPException(400, "name cannot be empty")
    return get_catalog().put(info.model_copy(update=changes))


@router.delete("/api/datasets/{dataset_id}", dependencies=[Depends(require_client)])
def delete_dataset(dataset_id: str) -> dict:
    if not get_catalog().delete(dataset_id):
        raise HTTPException(404, "dataset not found")
    return {"deleted": dataset_id}


# ─── ingest ───────────────────────────────────────────────────────────────────

@router.post("/api/datasets/upload", dependencies=[Depends(require_client)])
async def upload(files: list[UploadFile] = File(...), name: str | None = Form(default=None),
                 tags: str = Form(default="")) -> dict:
    tag_list = [t.strip() for t in tags.split(",") if t.strip()]
    added, errors = [], []
    with tempfile.TemporaryDirectory(prefix="are-upload-", ignore_cleanup_errors=True) as tmp:
        for f in files:
            fname = Path(f.filename or "upload").name
            dest = Path(tmp) / fname
            size = 0
            with open(dest, "wb") as out:
                while chunk := await f.read(1 << 20):
                    size += len(chunk)
                    if size > MAX_UPLOAD_BYTES:
                        errors.append(f"{fname}: larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB")
                        break
                    out.write(chunk)
            if size > MAX_UPLOAD_BYTES:
                continue
            try:
                if ingest.DB_FORMATS.get(dest.suffix.lower()):
                    # an uploaded database: every table becomes a dataset (the Database tab needs a path on this PC,
                    # which a visitor through a tunnel cannot give)
                    tables = ingest.db_tables(str(dest))[:MAX_DB_TABLES]
                    if not tables:
                        raise ingest.IngestError("the database has no tables")
                    for t in tables:
                        for info in ingest.import_database(get_catalog(), str(dest), table=t, name=f"{dest.stem} — {t}",
                                                           tags=tag_list):
                            # an upload, like any uploaded file: its temporary copy is gone afterwards
                            info.kind = "upload"
                            info.source = DatasetSource(kind="upload", table=t)
                            get_catalog().put(info)
                            added.append(info)
                else:
                    added += ingest.import_file(get_catalog(), dest, name=name if len(files) == 1 else None,
                                                kind="upload", tags=tag_list, keep_source=False)
            except Exception as e:  # report per file
                errors.append(f"{fname}: {str(e).splitlines()[0][:300]}")
    if not added and errors:
        raise HTTPException(400, "; ".join(errors))
    return {"datasets": added, "errors": errors}


class ImportRequest(BaseModel):
    kind: Literal["file", "folder", "url", "database"]
    path: str | None = None
    url: str | None = None
    database: str | None = None
    table: str | None = None
    query: str | None = None
    sheet: str | None = None
    name: str | None = None
    tags: list[str] = []


@router.post("/api/datasets/import", dependencies=[Depends(require_client)])
def import_source(req: ImportRequest) -> dict:
    cat = get_catalog()
    try:
        if req.kind == "file":
            if not req.path:
                raise ingest.IngestError("path is required")
            return {"datasets": ingest.import_file(cat, Path(req.path).expanduser(), name=req.name, sheet=req.sheet,
                                                   tags=req.tags), "errors": []}
        if req.kind == "folder":
            if not req.path:
                raise ingest.IngestError("path is required")
            done, skipped = ingest.import_folder(cat, Path(req.path).expanduser(), tags=req.tags)
            return {"datasets": done, "errors": skipped}
        if req.kind == "url":
            if not req.url:
                raise ingest.IngestError("url is required")
            return {"datasets": ingest.import_url(cat, req.url, name=req.name, tags=req.tags), "errors": []}
        if not req.database:
            raise ingest.IngestError("database is required")
        return {"datasets": ingest.import_database(cat, req.database, table=req.table, query=req.query,
                                                   name=req.name, tags=req.tags), "errors": []}
    except (ingest.IngestError, OSError, ValueError) as e:
        raise _bad(e) from e
    except Exception as e:  # driver/parse errors from pandas, openpyxl, sqlalchemy, duckdb
        raise HTTPException(400, f"{type(e).__name__}: {str(e).splitlines()[0][:300]}") from e


class InspectRequest(BaseModel):
    path: str | None = None
    database: str | None = None


@router.post("/api/datasets/inspect", dependencies=[Depends(require_client)])
def inspect_source(req: InspectRequest) -> dict:
    """Before importing: the sheets of an Excel file or the tables of a database."""
    try:
        if req.database:
            return {"tables": ingest.db_tables(req.database)}
        if req.path:
            p = Path(req.path).expanduser()
            fmt = ingest.detect_format(p)
            if fmt in ("sqlite", "duckdb"):
                return {"format": fmt, "tables": ingest.db_tables(str(p))}
            return {"format": fmt, "sheets": ingest.excel_sheets(p) if fmt == "xlsx" else []}
    except Exception as e:
        raise HTTPException(400, f"{str(e).splitlines()[0][:300]}") from e
    raise HTTPException(400, "give a path or a database")


@router.post("/api/datasets/{dataset_id}/refresh", dependencies=[Depends(require_client)])
def refresh_dataset(dataset_id: str, database: str | None = None) -> DatasetInfo:
    try:
        return ingest.refresh(get_catalog(), _dataset(dataset_id), database)
    except Exception as e:
        raise HTTPException(400, f"{str(e).splitlines()[0][:300]}") from e


@router.post("/api/datasets/samples", dependencies=[Depends(require_client)])
def add_samples() -> dict:
    return {"datasets": load_samples(get_catalog())}


# ─── read ─────────────────────────────────────────────────────────────────────

@router.get("/api/datasets/{dataset_id}/preview")
def preview_dataset(dataset_id: str, limit: int = 100, offset: int = 0) -> QueryResult:
    info = _dataset(dataset_id)
    return query.preview(info, get_catalog().parquet_path(dataset_id), min(limit, 5000), offset)


@router.post("/api/query")
def run_query(spec: QuerySpec) -> QueryResult:
    info = _dataset(spec.dataset_id)
    try:
        return query.run_query(spec, info, get_catalog().parquet_path(info.id))
    except query.QueryError as e:
        raise _bad(e) from e


class ExprCheck(BaseModel):
    dataset_id: str
    expr: str
    earlier: list[dict] = []


@router.post("/api/query/check-expr")
def check_expr(req: ExprCheck) -> dict:
    from services.common.are_types import CalculatedField
    info = _dataset(req.dataset_id)
    try:
        col = query.check_expr(req.expr, info, get_catalog().parquet_path(info.id),
                               [CalculatedField(**c) for c in req.earlier])
        return {"ok": True, "type": col.type, "role": col.role}
    except query.QueryError as e:
        return {"ok": False, "error": str(e).replace("calculated field '__probe__': ", "")}


@router.get("/api/datasets/{dataset_id}/export")
def export_dataset(dataset_id: str, format: Literal["csv", "parquet", "xlsx", "json"] = "csv"):
    info = _dataset(dataset_id)
    pq = get_catalog().parquet_path(dataset_id)
    safe = "".join(ch if ch.isalnum() or ch in "-_ ." else "_" for ch in info.name).strip() or "dataset"
    if format == "parquet":
        return FileResponse(pq, filename=f"{safe}.parquet", media_type="application/vnd.apache.parquet")
    con = engine.connect()
    try:
        if format == "xlsx":
            df = con.execute(f"SELECT * FROM {engine.parquet_source(pq)} LIMIT 1048575").df()
            buf = io.BytesIO()
            df.to_excel(buf, index=False, engine="openpyxl")
            buf.seek(0)
            return StreamingResponse(buf, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                     headers={"Content-Disposition": f'attachment; filename="{safe}.xlsx"'})
        tmp = Path(tempfile.mkdtemp(prefix="are-export-")) / f"{safe}.{format}"
        fmt_sql = "FORMAT csv, HEADER true" if format == "csv" else "FORMAT json, ARRAY true"
        con.execute(f"COPY (SELECT * FROM {engine.parquet_source(pq)}) TO {quote_str(str(tmp))} ({fmt_sql})")
    finally:
        con.close()
    from starlette.background import BackgroundTask
    return FileResponse(tmp, filename=tmp.name, media_type="text/csv" if format == "csv" else "application/json",
                        background=BackgroundTask(shutil.rmtree, tmp.parent, True))


# ─── older /api/data/* routes (Grid, Dashboard), now backed by the catalog ─────

_LEGACY_TYPES = (("INT", "integer"), ("DOUBLE", "number"), ("FLOAT", "number"), ("DECIMAL", "number"),
                 ("REAL", "number"), ("BOOL", "boolean"), ("DATE", "date"), ("TIME", "datetime"))
LEGACY_MAX_ROWS = 50_000


def _legacy_type(duck: str) -> str:
    up = duck.upper()
    return next((t for k, t in _LEGACY_TYPES if k in up), "string")


@router.get("/api/data/datasets")
def legacy_list() -> dict:
    return {"datasets": [{"id": d.id, "title": d.name, "description": d.description, "rowCount": d.row_count,
                          "path": d.source.path or d.source.url or d.source.database or "", "type": d.kind}
                         for d in get_catalog().list()]}


@router.get("/api/data/{ref}")
def legacy_rows(ref: str, format: str = "json") -> dict:
    info = get_catalog().find(ref)
    if not info:
        raise HTTPException(404, f"no dataset '{ref}': add it on the Data page first")
    res = query.preview(info, get_catalog().parquet_path(info.id), LEGACY_MAX_ROWS)
    return {"ref": info.id, "name": info.name, "columns": [{"name": c.name, "type": _legacy_type(c.type)} for c in res.columns],
            "rows": res.rows, "rowCount": info.row_count, "truncated": res.truncated}


class GridSave(BaseModel):
    columns: list[str]
    rows: list[list]


@router.post("/api/data/{ref}/save", dependencies=[Depends(require_client)])
def legacy_save(ref: str, body: GridSave) -> dict:
    """Write edited grid contents back as the dataset's new version (the previous version is kept as a backup)."""
    import pandas as pd
    info = get_catalog().find(ref)
    if not info:
        raise HTTPException(404, "dataset not found")
    if info.row_count > LEGACY_MAX_ROWS:
        raise HTTPException(400, f"the grid shows only the first {LEGACY_MAX_ROWS} rows; saving would drop data")
    if len(set(body.columns)) != len(body.columns) or any(len(r) > len(body.columns) for r in body.rows):
        raise HTTPException(400, "columns must be unique and rows no wider than the header")
    df = pd.DataFrame([r + [None] * (len(body.columns) - len(r)) for r in body.rows], columns=body.columns)
    def numeric_if_possible(col):
        try:
            return pd.to_numeric(col)
        except (ValueError, TypeError):
            return col
    df = df.apply(numeric_if_possible)
    pq = get_catalog().parquet_path(info.id)
    backup = pq.with_name("data.prev.parquet")
    shutil.copy2(pq, backup)
    con = engine.connect()
    try:
        con.register("frame", df)
        tmp = pq.with_name("data.new.parquet")
        con.execute(f"COPY (SELECT * FROM frame) TO {quote_str(str(tmp))} (FORMAT parquet, COMPRESSION zstd)")
    finally:
        con.close()
    os.replace(tmp, pq)
    updated = ingest.finalize(get_catalog(), info.id, name=info.name, kind=info.kind, fmt=info.format,
                              source=info.source, description=info.description, tags=info.tags, created_at=info.created_at)
    return {"status": "saved", "ref": info.id, "rowCount": updated.row_count}
