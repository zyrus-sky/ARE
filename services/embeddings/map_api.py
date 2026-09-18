"""Workspace map API (implementation_plan.md §20): datasets, papers and pipelines laid out by similarity."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from services.data.api import require_client
from services.embeddings import workspace_map

router = APIRouter(prefix="/api/map", tags=["map"])


class Settings(BaseModel):
    enabled: bool


class Skip(BaseModel):
    skip: bool


@router.get("")
def get_map(threshold: float = workspace_map.DEFAULT_THRESHOLD) -> dict:
    return workspace_map.get_map().build(threshold)


@router.post("/settings", dependencies=[Depends(require_client)])
def settings(req: Settings) -> dict:
    workspace_map.get_map().set_enabled(req.enabled)
    return {"enabled": workspace_map.get_map().enabled}


@router.post("/items/{item_id}/skip", dependencies=[Depends(require_client)])
def skip(item_id: str, req: Skip) -> dict:
    kind, _, ref = item_id.partition(":")
    if kind not in ("dataset", "paper", "pipeline") or not ref.replace("-", "").isalnum():
        raise HTTPException(400, "not a map item")
    workspace_map.get_map().set_skipped(item_id, req.skip)
    return {"id": item_id, "skipped": req.skip}
