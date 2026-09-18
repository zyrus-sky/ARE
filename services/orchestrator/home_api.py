"""Home page API (F4): recent items across the app, and recent activity with real timings."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter

router = APIRouter(tags=["home"])


def _iso(t: float | None) -> str:
    return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="seconds") if t else ""


def _item(kind: str, id: str, title: str, subtitle: str, updated_at: str, status: str | None = None, ref: dict | None = None) -> dict:
    return {"kind": kind, "id": id, "title": title, "subtitle": subtitle, "updated_at": updated_at, "status": status, "ref": ref or {}}


def _paper_title(job) -> str:
    r = job.readiness
    return (r.paper.title if r and r.paper and r.paper.title else None) or job.query


@router.get("/api/home/recent")
def recent(limit: int = 16) -> list[dict]:
    """Most recently changed datasets, sheets, dashboards, pipelines, Ask sessions, papers and builds."""
    from services.blocks.jobs import get_store as builds
    from services.data.api import get_catalog
    from services.data.workbook_api import get_store as workbooks
    from services.flow.agent import get_store as asks
    from services.flow.api import list_pipelines
    from services.intake.jobs import get_store as intakes

    limit = min(max(limit, 1), 100)
    items: list[dict] = []
    names: dict[str, str] = {}
    for d in get_catalog().list():
        names[d.id] = d.name
        items.append(_item("dataset", d.id, d.name, f"{d.row_count:,} rows · {d.format}", d.updated_at))
    wb = workbooks()
    for s in wb.list_sheets():
        items.append(_item("sheet", s.id, s.name, f"{s.mark} · {names.get(s.dataset_id, 'missing dataset')}", s.updated_at,
                           ref={"dataset_id": s.dataset_id}))
    for b in wb.list_dashboards():
        items.append(_item("dashboard", b.id, b.name, f"{len(b.widgets)} widget{'s' if len(b.widgets) != 1 else ''}", b.updated_at))
    for p in list_pipelines():
        items.append(_item("pipeline", p["id"], p["name"], f"{p['nodes']} nodes", p["updated_at"]))
    for a in asks().list(limit):
        items.append(_item("ask", a.id, a.title or a.question, a.question if a.title else "question", _iso(a.updated), a.status))
    for j in intakes().list(limit):
        items.append(_item("paper", j.id, _paper_title(j), j.query, j.updated_at, j.status))
    for b in builds().list(limit=limit):
        items.append(_item("build", b.id, b.block_id, b.repo_url, b.updated_at, b.status, ref={"intake_job_id": b.intake_job_id}))
    items.sort(key=lambda i: i["updated_at"] or "", reverse=True)
    return items[:limit]


def _span(name: str, status: str, start: float | None, end: float | None, detail: str = "") -> dict:
    return {"name": name, "status": status, "start": start, "end": end,
            "duration_ms": round((end - start) * 1000, 1) if start and end else None, "detail": detail}


def _last_line(text: str | None) -> str:
    lines = (text or "").strip().splitlines()
    return lines[-1][:300] if lines else ""


def _ts(iso: str) -> float | None:
    try:
        return datetime.fromisoformat(iso).timestamp()
    except (TypeError, ValueError):
        return None


@router.get("/api/activity")
def activity(limit: int = 30) -> list[dict]:
    """Recent work with its parts and timings: canvas and Ask runs (per node), Ask sessions, paper intake, builds.

    Run timings come from the flow engine's in-memory run list, so they cover runs since the backend started.
    """
    from services.blocks.jobs import get_store as builds
    from services.flow import engine
    from services.flow.agent import get_store as asks
    from services.intake.jobs import get_store as intakes

    limit = min(max(limit, 1), 200)
    out: list[dict[str, Any]] = []
    for r in engine.recent_runs():
        if r.source == "schema":
            continue
        labels = {n["id"]: (n.get("data") or {}).get("label") or n.get("type") for n in r.graph.get("nodes") or []}
        spans, t = [], r.started
        for nid, st in r.states.items():
            dur = (st.duration_ms or 0) / 1000
            spans.append(_span(labels.get(nid, nid), st.status, t, t + dur if st.duration_ms is not None else None, st.error or ""))
            t += dur
        out.append({"kind": "run", "id": r.id, "title": f"{ {'ask': 'Ask', 'report': 'Report'}.get(r.source, 'Canvas')} run · {len(r.states)} nodes",
                    "status": r.status, "start": r.started, "end": r.finished, "spans": spans})
    for a in asks().list(limit):
        spans = [_span(e["text"], "done", e["t"], (a.log[i + 1]["t"] if i + 1 < len(a.log) else a.updated))
                 for i, e in enumerate(a.log)]
        out.append({"kind": "ask", "id": a.id, "title": a.title or a.question, "status": a.status, "start": a.created,
                    "end": a.updated if a.status not in ("planning", "running", "repairing", "explaining") else None, "spans": spans})
    for j in intakes().list(limit):
        start, spans, t = _ts(j.created_at), [], _ts(j.created_at)
        for st in j.stages:
            end = t + st.elapsed_s if (t and st.elapsed_s is not None) else None
            spans.append(_span(st.name, st.state, t, end, st.detail or ""))
            t = end or t
        out.append({"kind": "paper", "id": j.id, "title": _paper_title(j), "status": j.status, "start": start,
                    "end": _ts(j.updated_at) if j.status in ("done", "failed") else None, "spans": spans})
    for b in builds().list(limit=limit):
        res = b.result or {}
        spans = [_span(f"attempt {a.get('n', i + 1)}: {a.get('base_image') or ''}".strip(), "done" if a.get("ok") else "failed",
                       None, None, "" if a.get("ok") else _last_line(a.get("log_tail")))
                 for i, a in enumerate(res.get("attempts") or []) if isinstance(a, dict)]
        out.append({"kind": "build", "id": b.id, "title": b.block_id, "status": b.status, "start": _ts(b.created_at),
                    "end": _ts(b.updated_at) if b.status not in ("queued", "running") else None, "spans": spans})
    out.sort(key=lambda a: a["start"] or 0, reverse=True)
    return out[:limit]


_STATUS: dict[str, Any] = {"at": 0.0, "value": None}


@router.get("/api/system/status")
def system_status() -> dict:
    """What the status bar shows: the container engine, model backends and work in progress (cached for 15 s, so the
    bar can poll it cheaply)."""
    import time
    if _STATUS["value"] is not None and time.monotonic() - _STATUS["at"] < 15:
        return _STATUS["value"]
    from services.flow import llm
    from services.sandbox.container.runtime import DockerCLI
    docker = DockerCLI()
    version = None
    if docker.exe:
        r = docker(["version", "--format", "{{.Server.Version}}"], timeout=8)
        version = r.out.strip() if r.ok else None
    running = [a for a in activity(60) if a.get("status") in ("running", "queued", "planning", "repairing", "explaining", "building")]
    value = {
        "engine": {"name": docker.engine if docker.exe else None, "available": version is not None, "version": version},
        "llm": llm.backends(),
        "running": [{"kind": a["kind"], "title": a["title"], "status": a["status"]} for a in running[:8]],
    }
    _STATUS.update(at=time.monotonic(), value=value)
    return value
