"""Reports API (implementation_plan.md §20, §21.2): a report from a Canvas pipeline, an Ask answer or a dashboard, its
exports."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field

from services.common.are_types import DashboardSpec, Filter
from services.data.api import require_client
from services.reports import pipeline_report
from services.reports.export import CSP
from services.reports.render import ReportTemplateError, list_templates

router = APIRouter(prefix="/api/reports", tags=["reports"])


class CreateReport(BaseModel):
    title: str = Field("", max_length=200)
    template: str = "builtin:full"
    graph: dict[str, Any] | None = None       # a Canvas pipeline …
    run_id: str | None = None                 # … and its last run
    pipeline_id: str | None = None
    pipeline_name: str = ""
    ask_session: str | None = None            # or an Ask answer: its pipeline, run, answer and caveats
    dashboard: DashboardSpec | None = None    # or a dashboard as shown (saved or not) …
    filters: list[Filter] = []                # … with the filters in force (the board's and its cross-filters)


@router.get("/templates")
def templates() -> list[dict]:
    return [t.public() for t in list_templates()]


@router.get("")
def recent(limit: int = 30) -> list[dict]:
    return pipeline_report.get_store().list(max(1, min(limit, 100)))


@router.post("", dependencies=[Depends(require_client)])
def create(req: CreateReport) -> dict:
    kw: dict[str, Any] = {}
    if req.dashboard:
        try:
            return pipeline_report.get_store().create_dashboard(req.dashboard, req.filters, title=req.title)
        except pipeline_report.ReportError as e:
            raise HTTPException(400, str(e)) from e
    if req.ask_session:
        from services.flow.agent import get_store as ask_store
        s = ask_store().get(req.ask_session)
        if not s or not s.graph:
            raise HTTPException(404, "no pipeline for that question")
        run = s.to_dict().get("run") or {}
        kw = {"graph": s.graph, "states": run.get("states"), "run_id": s.run_id, "summary": s.answer, "caveats": s.caveats,
              "answer_nodes": s.answer_nodes, "question": s.question, "title": req.title or s.title or s.question[:120],
              "source": "ask"}
    elif req.graph:
        kw = {"graph": req.graph, "run_id": req.run_id, "pipeline": req.pipeline_name, "pipeline_id": req.pipeline_id,
              "title": req.title or req.pipeline_name or "Report", "source": "canvas"}
    else:
        raise HTTPException(400, "give a pipeline or an Ask session")
    try:
        return pipeline_report.get_store().create(template=req.template, **kw)
    except (pipeline_report.ReportError, ReportTemplateError) as e:
        raise HTTPException(400, str(e)) from e


@router.get("/{rid}")
def get(rid: str) -> dict:
    try:
        rep = pipeline_report.get_store().get(rid)
    except pipeline_report.ReportError as e:
        raise HTTPException(400, str(e)) from e
    if not rep:
        raise HTTPException(404, "report not found")
    return rep


@router.get("/{rid}/view", response_class=HTMLResponse)
def view(rid: str):
    """The HTML export, for reading in the app (shown in a sandboxed frame) or printing to PDF."""
    try:
        path, _ = pipeline_report.get_store().export(rid, "html")
    except pipeline_report.ReportError as e:
        raise HTTPException(404, str(e)) from e
    return HTMLResponse(path.read_text(encoding="utf-8"), headers={"Content-Security-Policy": CSP})


@router.get("/{rid}/download")
def download(rid: str, format: str = "html"):
    store = pipeline_report.get_store()
    try:
        path, media = store.export(rid, format)
        rep = store.get(rid) or {}
    except pipeline_report.ReportError as e:
        raise HTTPException(400, str(e)) from e
    stem = "".join(c if c.isalnum() or c in " -_" else "_" for c in rep.get("title", "report")).strip()[:80] or "report"
    return FileResponse(path, media_type=media, filename=f"{stem}{path.suffix}")
