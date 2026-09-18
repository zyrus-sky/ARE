"""Find data and papers online (implementation_plan.md §19): searches by agy, results checked by the host."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from services.data.api import get_catalog, require_client
from services.intake import finder

router = APIRouter(prefix="/api/find", tags=["find"])


class FindRequest(BaseModel):
    query: str
    kind: str = "datasets"            # datasets | papers


@router.post("", response_model=finder.FindJob, status_code=202, dependencies=[Depends(require_client)])
def start(req: FindRequest) -> finder.FindJob:
    try:
        return finder.get_store().start(req.query, req.kind)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@router.get("", response_model=list[finder.FindJob])
def recent(limit: int = 20) -> list[finder.FindJob]:
    return finder.get_store().list(min(max(limit, 1), 100))


@router.get("/{job_id}", response_model=finder.FindJob)
def get(job_id: str) -> finder.FindJob:
    job = finder.get_store().get(job_id)
    if not job:
        raise HTTPException(404, "search not found")
    return job


@router.post("/{job_id}/results/{index}/import", dependencies=[Depends(require_client)])
def import_result(job_id: str, index: int) -> list[dict]:
    """Adds a dataset the search found to the data catalog (the URL import, with its size limit)."""
    try:
        infos = finder.get_store().import_result(job_id, index, get_catalog())
    except KeyError as e:
        raise HTTPException(404, "search not found") from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except Exception as e:        # the download or the file itself failed: say why
        raise HTTPException(502, f"could not add it: {str(e)[:300]}") from e
    return [i.model_dump() for i in infos]
