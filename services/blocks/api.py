"""HTTP API for sandboxed builds (P2), wrapping them as verified blocks and the block registry (P3/P4)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from services.blocks import verify, wrap
from services.blocks.jobs import BuildRequestError, get_store
from services.blocks.registry import get_registry
from services.common.are_types import BuildJob, WrapJob
from services.data.api import require_client
from services.intake.jobs import get_store as get_intake_store
from services.sandbox.container.runtime import DockerCLI

router = APIRouter(prefix="/api/blocks", tags=["blocks"])


class BuildStart(BaseModel):
    intake_job_id: str
    gpu: bool = False


@router.get("/status")
def sandbox_status() -> dict:
    docker = DockerCLI()
    up = docker.available()
    return {"container_runtime": bool(docker.exe), "engine": docker.engine if docker.exe else None, "running": up,
            "gpu": up and docker.gpu_available()}


@router.post("/build", response_model=BuildJob, status_code=202)
def start_build(req: BuildStart) -> BuildJob:
    intake = get_intake_store().get(req.intake_job_id)
    if not intake:
        raise HTTPException(status_code=404, detail="Intake job not found")
    try:
        return get_store().submit(intake, gpu=req.gpu)
    except BuildRequestError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/builds", response_model=list[BuildJob])
def list_builds(intake_job_id: str | None = None, limit: int = 50) -> list[BuildJob]:
    return get_store().list(intake_job_id, min(max(limit, 1), 200))


@router.get("/builds/{build_id}", response_model=BuildJob)
def get_build(build_id: str) -> BuildJob:
    job = get_store().get(build_id)
    if not job:
        raise HTTPException(status_code=404, detail="Build not found")
    return job


# ─── wrap → verify → register (P3) ────────────────────────────────────────────

class WrapStart(BaseModel):
    build_id: str | None = None
    intake_job_id: str | None = None
    image: str | None = None


@router.post("/wrap", response_model=WrapJob, status_code=202, dependencies=[Depends(require_client)])
def start_wrap(req: WrapStart) -> WrapJob:
    """Wrap a built image as a verified block: from a build of the Library, or an image plus its paper's intake job."""
    image, intake_id = req.image, req.intake_job_id
    if req.build_id:
        build = get_store().get(req.build_id)
        if not build:
            raise HTTPException(404, "build not found")
        if build.status != "built" or not (build.result or {}).get("image"):
            raise HTTPException(400, "the build has no image yet")
        image, intake_id = build.result["image"], intake_id or build.intake_job_id
    if not image or not image.startswith(("are-block/", "localhost/are-block/")):
        raise HTTPException(400, "give a build_id, or an are-block/… image built by ARE")
    if intake_id and not get_intake_store().get(intake_id):
        raise HTTPException(404, "intake job not found")
    if not DockerCLI().available():
        raise HTTPException(503, verify.NO_ENGINE)
    return wrap.get_store().submit(image, intake_job_id=intake_id, build_id=req.build_id)


@router.get("/wraps", response_model=list[WrapJob])
def list_wraps(limit: int = 30) -> list[WrapJob]:
    return wrap.get_store().list(min(max(limit, 1), 200))


@router.get("/wraps/{job_id}", response_model=WrapJob)
def get_wrap(job_id: str) -> WrapJob:
    job = wrap.get_store().get(job_id)
    if not job:
        raise HTTPException(404, "wrap job not found")
    return job


def _block(block_id: str):
    m = get_registry().get(block_id)
    if not m:
        raise HTTPException(404, "block not found")
    return m


@router.get("/registry")
def list_blocks() -> list[dict]:
    reg = get_registry()
    return [reg.summary(m) for m in reg.list()]


@router.get("/registry/{block_id}")
def get_block(block_id: str) -> dict:
    m = _block(block_id)
    reg = get_registry()
    return {**reg.summary(m), "adapter": reg.adapter_code(m.id), "method_card": reg.method_card(m.id)}


class AdapterEdit(BaseModel):
    code: str


@router.put("/registry/{block_id}/adapter", dependencies=[Depends(require_client)])
def edit_adapter(block_id: str, req: AdapterEdit) -> dict:
    _block(block_id)
    try:
        m = get_registry().update_adapter(block_id, req.code)
    except SyntaxError as e:
        raise HTTPException(400, f"syntax error at line {e.lineno}: {e.msg}") from e
    return get_registry().summary(m)


@router.post("/registry/{block_id}/verify", response_model=WrapJob, status_code=202, dependencies=[Depends(require_client)])
def reverify(block_id: str) -> WrapJob:
    m = _block(block_id)
    if not DockerCLI().available():          # a check that cannot run must not replace the block's last result
        raise HTTPException(503, verify.NO_ENGINE)
    return wrap.get_store().submit(m.runtime.image or "", block_id=block_id, mode="verify")


class CheckStart(BaseModel):
    kind: Literal["l2", "shift", "spot"]
    folder: str | None = None          # an uploaded folder of inputs (/api/flow/uploads)
    truth: str | None = None           # an uploaded folder of ground truth (masks, or a CSV of boxes)
    reported: str | None = None        # L2: the value the paper reports, e.g. "0.88" or "88.1%"


def _uploaded(path: str | None) -> Path | None:
    """Only folders uploaded to ARE (data/flow/uploads/<id>) are checked, never an arbitrary path."""
    if not path:
        return None
    from services.flow import engine
    root = (engine.ROOT / "uploads").resolve()
    p = Path(path).resolve()
    if root not in p.parents or not p.is_dir():
        raise HTTPException(400, "use a folder uploaded to ARE")
    return p


@router.post("/registry/{block_id}/check", response_model=WrapJob, status_code=202, dependencies=[Depends(require_client)])
def start_check(block_id: str, req: CheckStart) -> WrapJob:
    """A further check on the user's data: L2 against the paper's reported metric, domain shift, or a spot-check."""
    m = _block(block_id)
    folder, truth = _uploaded(req.folder), _uploaded(req.truth)
    if req.kind == "l2" and not (folder and truth):
        raise HTTPException(400, "L2 needs the evaluation inputs and their ground truth")
    if req.kind == "shift" and not folder:
        raise HTTPException(400, "give the folder of inputs to check on")
    if not DockerCLI().available():
        raise HTTPException(503, verify.NO_ENGINE)
    files = sum(1 for f in folder.rglob("*") if f.is_file()) if folder else None
    check = {"kind": req.kind, "folder": str(folder) if folder else None, "truth": str(truth) if truth else None,
             "reported": (req.reported or "").strip()[:80] or None, "files": files}
    return wrap.get_store().submit(m.runtime.image or "", block_id=block_id, mode="check", check=check)


class SpotVerdict(BaseModel):
    verdict: Literal["right", "wrong"]
    note: str = ""


@router.post("/registry/{block_id}/spot-check", dependencies=[Depends(require_client)])
def spot_verdict(block_id: str, req: SpotVerdict) -> dict:
    _block(block_id)
    try:
        return wrap.get_store().spot_verdict(block_id, req.verdict, req.note)
    except wrap.WrapError as e:
        raise HTTPException(400, str(e)) from e


@router.get("/registry/{block_id}/spot/{name}")
def spot_preview(block_id: str, name: str):
    from fastapi.responses import FileResponse
    _block(block_id)
    if not re.fullmatch(r"(input|output)-\d{1,2}\.png", name):
        raise HTTPException(404, "not a spot-check preview")
    f = get_registry()._dir(block_id) / "spot" / name
    if not f.is_file():
        raise HTTPException(404, "no such preview")
    return FileResponse(f, media_type="image/png", headers={"Cache-Control": "no-cache"})


@router.delete("/registry/{block_id}", dependencies=[Depends(require_client)])
def delete_block(block_id: str) -> dict:
    _block(block_id)
    get_registry().delete(block_id)
    return {"deleted": block_id}
