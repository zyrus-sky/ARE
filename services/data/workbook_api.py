"""Sheets, dashboards and derived datasets (F2)."""

from __future__ import annotations

import shutil

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from services.common.are_types import DashboardSpec, DatasetInfo, DatasetSource, Filter, SheetResult, SheetSpec
from services.data import ingest, query
from services.data.api import _dataset, get_catalog, require_client
from services.data.catalog import new_id
from services.data.sheets import SheetError, WorkbookStore, compile_sheet, run_sheet, suggest_sheet

router = APIRouter(tags=["workbooks"])
_store: WorkbookStore | None = None


def get_store() -> WorkbookStore:
    global _store
    if _store is None:
        _store = WorkbookStore(get_catalog().root / "catalog.db")
    return _store


def _run(sheet: SheetSpec, filters: list[Filter]) -> SheetResult:
    info = _dataset(sheet.dataset_id)
    try:
        return run_sheet(sheet, info, get_catalog().parquet_path(info.id), filters)
    except (SheetError, query.QueryError) as e:
        raise HTTPException(400, str(e)) from e


# ─── sheets ───────────────────────────────────────────────────────────────────

class RunSheet(BaseModel):
    sheet: SheetSpec
    filters: list[Filter] = []


class RunSaved(BaseModel):
    filters: list[Filter] = []


@router.post("/api/sheets/run")
def run_adhoc(req: RunSheet) -> SheetResult:
    return _run(req.sheet, req.filters)


@router.get("/api/sheets")
def list_sheets(dataset_id: str | None = None) -> list[SheetSpec]:
    return get_store().list_sheets(dataset_id)


@router.get("/api/sheets/suggest/{dataset_id}")
def suggest(dataset_id: str) -> SheetSpec:
    return suggest_sheet(_dataset(dataset_id))


@router.post("/api/sheets", dependencies=[Depends(require_client)])
def save_sheet(sheet: SheetSpec) -> SheetSpec:
    _dataset(sheet.dataset_id)
    if not sheet.name.strip():
        raise HTTPException(400, "sheet name cannot be empty")
    try:
        compile_sheet(sheet, _dataset(sheet.dataset_id))   # reject sheets that cannot run
        return get_store().save_sheet(sheet)
    except SheetError as e:
        raise HTTPException(400, str(e)) from e


@router.get("/api/sheets/{sheet_id}")
def get_sheet(sheet_id: str) -> SheetSpec:
    sheet = get_store().get_sheet(sheet_id)
    if not sheet:
        raise HTTPException(404, "sheet not found")
    return sheet


@router.post("/api/sheets/{sheet_id}/run")
def run_saved(sheet_id: str, req: RunSaved) -> SheetResult:
    return _run(get_sheet(sheet_id), req.filters)


@router.delete("/api/sheets/{sheet_id}", dependencies=[Depends(require_client)])
def delete_sheet(sheet_id: str) -> dict:
    if not get_store().delete_sheet(sheet_id):
        raise HTTPException(404, "sheet not found")
    return {"deleted": sheet_id}


class SaveAsDataset(BaseModel):
    sheet: SheetSpec
    name: str
    description: str = ""


@router.post("/api/sheets/save-as-dataset", dependencies=[Depends(require_client)])
def sheet_to_dataset(req: SaveAsDataset) -> DatasetInfo:
    """The sheet's full result (no row limit) as a new, derived dataset."""
    info = _dataset(req.sheet.dataset_id)
    try:
        q, _, _, _ = compile_sheet(req.sheet, info)
    except SheetError as e:
        raise HTTPException(400, str(e)) from e
    cat = get_catalog()
    ds_id = new_id()
    cat.dir_for(ds_id).mkdir(parents=True, exist_ok=True)
    try:
        query.materialize(q, info, cat.parquet_path(info.id), cat.parquet_path(ds_id))
        return ingest.finalize(cat, ds_id, name=req.name.strip() or f"{info.name} (derived)", kind="derived",
                               fmt="derived", description=req.description or f"Derived from {info.name}",
                               source=DatasetSource(kind="derived", query_spec={"sheet": req.sheet.model_dump(), "from": info.id}))
    except Exception as e:
        cat.delete(ds_id)
        shutil.rmtree(cat.dir_for(ds_id), ignore_errors=True)
        raise HTTPException(400, str(e).splitlines()[0][:300]) from e


# ─── dashboards ───────────────────────────────────────────────────────────────

@router.get("/api/dashboards")
def list_dashboards() -> list[DashboardSpec]:
    return get_store().list_dashboards()


@router.post("/api/dashboards", dependencies=[Depends(require_client)])
def save_dashboard(dash: DashboardSpec) -> DashboardSpec:
    if not dash.name.strip():
        raise HTTPException(400, "dashboard name cannot be empty")
    for w in dash.widgets:
        if w.kind == "sheet" and not (w.sheet_id and get_store().get_sheet(w.sheet_id)):
            raise HTTPException(400, f"widget {w.id} refers to a missing sheet")
        if not (0 <= w.x < 12 and 1 <= w.w <= 12 and w.x + w.w <= 12 and w.y >= 0 and 1 <= w.h <= 24):
            raise HTTPException(400, f"widget {w.id} has an invalid layout")
    return get_store().save_dashboard(dash)


@router.get("/api/dashboards/{dash_id}")
def get_dashboard(dash_id: str) -> DashboardSpec:
    dash = get_store().get_dashboard(dash_id)
    if not dash:
        raise HTTPException(404, "dashboard not found")
    return dash


@router.delete("/api/dashboards/{dash_id}", dependencies=[Depends(require_client)])
def delete_dashboard(dash_id: str) -> dict:
    if not get_store().delete_dashboard(dash_id):
        raise HTTPException(404, "dashboard not found")
    return {"deleted": dash_id}
