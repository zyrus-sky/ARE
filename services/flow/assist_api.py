"""Canvas assistant API (implementation_plan.md §16): conversations about the pipeline on the canvas."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from services.data.api import get_catalog, require_client
from services.flow import assist

router = APIRouter(prefix="/api/assist", tags=["assist"])


class AssistRequest(BaseModel):
    message: str = ""
    graph: dict = Field(default_factory=lambda: {"nodes": [], "edges": []})
    states: dict | None = None                    # the last canvas run: node id → {status, error, outputs}
    conversation_id: str | None = None
    dataset_ids: list[str] | None = None          # None: keep the conversation's scope
    paper_job: str | None = None                  # a Library intake job whose paper to apply
    implement_gaps: bool = True                   # start method jobs for the paper's steps no node can do (§18)
    for_job: str | None = None                    # this message places the node a method job produced (§18)


@router.post("", status_code=202, dependencies=[Depends(require_client)])
def send(req: AssistRequest) -> dict:
    if not req.message.strip() and not req.paper_job:
        raise HTTPException(400, "write a message")
    if len(req.message) > assist.MAX_MESSAGE_CHARS:
        raise HTTPException(400, f"the message is longer than {assist.MAX_MESSAGE_CHARS} characters")
    if not isinstance(req.graph.get("nodes", []), list) or not isinstance(req.graph.get("edges", []), list):
        raise HTTPException(400, "graph needs nodes and edges lists")
    cat = get_catalog()
    unknown = [i for i in req.dataset_ids or [] if not cat.get(i)]
    if unknown:
        raise HTTPException(404, f"unknown dataset(s): {', '.join(unknown)}")
    try:
        c = assist.get_store().send(req.message, {"nodes": req.graph.get("nodes", []), "edges": req.graph.get("edges", [])},
                                    req.conversation_id, req.states, req.dataset_ids, req.paper_job,
                                    implement_gaps=req.implement_gaps, for_job=req.for_job)
    except KeyError as e:
        raise HTTPException(404, f"not found: {e}") from e
    except RuntimeError as e:
        raise HTTPException(409, str(e)) from e
    return c.to_dict()


@router.get("/{cid}")
def get(cid: str) -> dict:
    c = assist.get_store().get(cid)
    if not c:
        raise HTTPException(404, "conversation not found")
    return c.to_dict()


@router.post("/{cid}/cancel", dependencies=[Depends(require_client)])
def cancel(cid: str) -> dict:
    return {"cancelled": assist.get_store().cancel(cid)}


@router.delete("/{cid}", dependencies=[Depends(require_client)])
def delete(cid: str) -> dict:
    if not assist.get_store().delete(cid):
        raise HTTPException(404, "conversation not found")
    return {"deleted": cid}
