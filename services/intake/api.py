"""HTTP API for paper intake (Library page)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from services.common.are_types import IntakeJob
from services.intake.http import MAX_PDF_BYTES
from services.intake.jobs import get_store

router = APIRouter(prefix="/api/intake", tags=["intake"])


class IntakeRequest(BaseModel):
    query: str


@router.post("", response_model=IntakeJob, status_code=202)
def start_intake(req: IntakeRequest) -> IntakeJob:
    """Start resolving an arXiv link/id, DOI, GitHub repo, Hugging Face model or free-text title."""
    query = req.query.strip()
    if not query or len(query) > 500:
        raise HTTPException(status_code=400, detail="Query must be 1-500 characters")
    return get_store().submit(query)


@router.post("/pdf", response_model=IntakeJob, status_code=202)
async def start_intake_pdf(request: Request) -> IntakeJob:
    """Start intake from an uploaded PDF (raw bytes body)."""
    body = await request.body()
    if not body.startswith(b"%PDF"):
        raise HTTPException(status_code=400, detail="Body must be a PDF file")
    if len(body) > MAX_PDF_BYTES:
        raise HTTPException(status_code=413, detail="PDF too large")
    name = request.headers.get("x-filename", "")[:200]
    return get_store().submit(name, pdf_bytes=body)


@router.get("", response_model=list[IntakeJob])
def list_intakes(limit: int = 50) -> list[IntakeJob]:
    return get_store().list(min(max(limit, 1), 200))


@router.get("/{job_id}", response_model=IntakeJob)
def get_intake(job_id: str) -> IntakeJob:
    job = get_store().get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Intake job not found")
    return job
