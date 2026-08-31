"""HTTP API for sandboxed block builds (P2)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from services.blocks.jobs import BuildRequestError, get_store
from services.common.are_types import BuildJob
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
