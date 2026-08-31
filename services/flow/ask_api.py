"""Ask API (F4): questions → pipelines (services/flow/agent.py), dataset-based suggestions, voice input."""

from __future__ import annotations

import os
import tempfile
import threading
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from services.data.api import get_catalog, require_client
from services.flow import agent, llm

router = APIRouter(prefix="/api/ask", tags=["ask"])

MAX_AUDIO_BYTES = 25 * 1024 * 1024
ASR_MODEL = os.environ.get("ARE_ASR_MODEL", "base")


class AskRequest(BaseModel):
    question: str = ""
    dataset_ids: list[str] = Field(default_factory=list)
    suggestion_id: str | None = None


def _session(sid: str) -> agent.Session:
    s = agent.get_store().get(sid)
    if not s:
        raise HTTPException(404, "session not found")
    return s


@router.get("/status")
def status() -> dict:
    """Which language-model backends can plan from a free-text question."""
    found = llm.backends()
    return {"llm": found, "can_plan": bool(found), "asr_model": ASR_MODEL}


@router.get("/suggestions")
def suggestions(dataset_id: str | None = None, limit: int = 6) -> list[dict]:
    cat = get_catalog()
    if dataset_id:
        info = cat.get(dataset_id)
        if not info:
            raise HTTPException(404, "dataset not found")
        pool = [info]
    else:
        pool = cat.list()
    return agent.suggestions(pool, min(max(limit, 1), 24))


@router.post("", status_code=202, dependencies=[Depends(require_client)])
def ask(req: AskRequest) -> dict:
    cat = get_catalog()
    unknown = [i for i in req.dataset_ids if not cat.get(i)]
    if unknown:
        raise HTTPException(404, f"unknown dataset(s): {', '.join(unknown)}")
    if req.suggestion_id:
        pool = [cat.get(i) for i in req.dataset_ids] if req.dataset_ids else cat.list()
        match = next((t for t in agent.suggestions(pool, 1000) if t["id"] == req.suggestion_id), None)
        if not match:
            raise HTTPException(404, "suggestion not found (the dataset may have changed); reload the suggestions")
        s = agent.get_store().start(match["title"], [match["dataset_id"]], plan=match["plan"], origin="suggestion")
        return s.to_dict()
    q = req.question.strip()
    if not q:
        raise HTTPException(400, "ask a question")
    if len(q) > agent.MAX_QUESTION_CHARS:
        raise HTTPException(400, f"the question is longer than {agent.MAX_QUESTION_CHARS} characters")
    return agent.get_store().start(q, req.dataset_ids).to_dict()


@router.get("")
def list_sessions(limit: int = 30) -> list[dict]:
    return [s.brief() for s in agent.get_store().list(min(max(limit, 1), 200))]


@router.get("/{sid}")
def get_session(sid: str) -> dict:
    return _session(sid).to_dict()


@router.post("/{sid}/cancel", dependencies=[Depends(require_client)])
def cancel(sid: str) -> dict:
    _session(sid)
    return {"cancelled": agent.get_store().cancel(sid)}


@router.delete("/{sid}", dependencies=[Depends(require_client)])
def delete(sid: str) -> dict:
    _session(sid)
    if not agent.get_store().delete(sid):
        raise HTTPException(500, "could not delete the session")
    return {"deleted": sid}


# ─── voice input ──────────────────────────────────────────────────────────────

_asr = None
_asr_lock = threading.Lock()


def _model():
    global _asr
    with _asr_lock:
        if _asr is None:
            try:
                from faster_whisper import WhisperModel
            except ImportError as e:
                raise HTTPException(503, "voice input needs faster-whisper (pip install faster-whisper)") from e
            _asr = WhisperModel(ASR_MODEL, device="cpu", compute_type="int8")
        return _asr


@router.post("/transcribe", dependencies=[Depends(require_client)])
async def transcribe(request: Request) -> dict:
    """Speech to text for the Ask box, locally with faster-whisper (the first use downloads the model)."""
    body = await request.body()
    if not body:
        raise HTTPException(400, "no audio received")
    if len(body) > MAX_AUDIO_BYTES:
        raise HTTPException(413, "recording too long")
    suffix = {"audio/webm": ".webm", "audio/ogg": ".ogg", "audio/wav": ".wav", "audio/mp4": ".m4a",
              "audio/mpeg": ".mp3"}.get((request.headers.get("content-type") or "").split(";")[0].strip(), ".webm")
    fd, name = tempfile.mkstemp(prefix="are-ask-", suffix=suffix)
    path = Path(name)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(body)
        import anyio
        return await anyio.to_thread.run_sync(_transcribe_file, path)
    finally:
        path.unlink(missing_ok=True)


def _transcribe_file(path: Path) -> dict:
    try:
        segments, info = _model().transcribe(str(path), vad_filter=True)
        text = " ".join(s.text.strip() for s in segments).strip()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(422, f"could not transcribe the recording: {str(e)[:200]}") from e
    return {"text": text, "language": info.language, "model": ASR_MODEL}
