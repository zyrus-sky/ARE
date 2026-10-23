"""Shared blocks API (/api/registry; implementation_plan.md §22.2): your publisher key, trusted keys, publishing a block
as a signed bundle with its index entry, reading an index, and installing from it (rebuilt and verified here)."""

from __future__ import annotations

import json
import re

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from services.data.api import require_client
from services.registry import install, share

router = APIRouter(prefix="/api/registry", tags=["registry"])


def _err(e: Exception) -> HTTPException:
    return HTTPException(400, str(e))


@router.get("/key")
def my_key() -> dict:
    """This computer's publisher key (made on first use); share the public key with people who install your blocks."""
    return share.Keys().mine()


@router.get("/trusted")
def trusted() -> list[dict]:
    return [{"key_id": k, **v} for k, v in share.Keys().trusted().items()]


class TrustKey(BaseModel):
    name: str
    public_key: str


@router.post("/trusted", dependencies=[Depends(require_client)])
def trust(req: TrustKey) -> dict:
    try:
        return share.Keys().trust(req.name, req.public_key.strip())
    except share.ShareError as e:
        raise _err(e) from e


@router.delete("/trusted/{key_id}", dependencies=[Depends(require_client)])
def untrust(key_id: str) -> dict:
    if not share.Keys().untrust(key_id):
        raise HTTPException(404, "no such trusted key")
    return {"deleted": key_id}


class Publish(BaseModel):
    index: str | None = None          # your index (URL or file), to return it with this entry merged in


@router.post("/publish/{block_id}", dependencies=[Depends(require_client)])
def publish(block_id: str, req: Publish) -> dict:
    """The block as a signed bundle and index entry in data/registry/outbox, for you to add to your index repository."""
    try:
        out = share.make_bundle(block_id)
        current = json.loads(share._fetch(req.index, share.MAX_INDEX_BYTES)) if req.index else None
    except (share.ShareError, ValueError) as e:
        raise _err(e) from e
    merged = share.merge_index(current, out["entry"])
    (share.ROOT / "outbox" / "index.json").write_text(json.dumps(merged, indent=1), encoding="utf-8")
    return {**out, "index_name": "index.json"}


@router.get("/outbox/{name}")
def outbox(name: str):
    if not re.fullmatch(r"[A-Za-z0-9.+_-]+\.(zip|json)", name):
        raise HTTPException(404, "not an outbox file")
    f = share.ROOT / "outbox" / name
    if not f.is_file():
        raise HTTPException(404, "no such file")
    return FileResponse(f, filename=f.name)


@router.get("/index")
def index(where: str) -> dict:
    try:
        return share.read_index(where.strip())
    except share.ShareError as e:
        raise _err(e) from e


class Install(BaseModel):
    where: str
    block_id: str


@router.post("/install", dependencies=[Depends(require_client)])
def start_install(req: Install) -> dict:
    """Install a block from an index: checked, rebuilt in the build sandbox and verified here (a background job)."""
    from services.blocks import verify
    from services.sandbox.container.runtime import DockerCLI
    if not DockerCLI().available():
        raise HTTPException(503, verify.NO_ENGINE)
    return install.get_store().start(req.where.strip(), req.block_id)


@router.get("/installs")
def installs() -> list[dict]:
    return install.get_store().list()


@router.get("/installs/{job_id}")
def install_job(job_id: str) -> dict:
    job = install.get_store().get(job_id)
    if not job:
        raise HTTPException(404, "no such install")
    return job
