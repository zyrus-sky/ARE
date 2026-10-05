"""Background jobs for packs: building runtimes and running tool tests, one at a time (they share the engine)."""

from __future__ import annotations

import logging
import queue
import shutil
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from services.packs import runtimes, tools
from services.packs.registry import DATA_DIR, PackRegistry, get_registry, now

log = logging.getLogger(__name__)


class PackJob(BaseModel):
    id: str
    kind: Literal["runtime", "test"]
    pack: str
    target: str                       # runtime id, tool id, or "*" (every tool of the pack)
    status: Literal["queued", "running", "done", "failed"] = "queued"
    log: list[dict[str, Any]] = Field(default_factory=list)
    result: dict[str, Any] | None = None
    error: str | None = None
    created_at: str
    updated_at: str


class PackJobs:
    def __init__(self, registry: PackRegistry | None = None, jobs_dir: Path = DATA_DIR / "jobs"):
        self._registry = registry
        self.jobs_dir = jobs_dir
        self._jobs: dict[str, PackJob] = {}
        self._lock = threading.Lock()
        self._queue: "queue.Queue[str]" = queue.Queue()
        self._worker: threading.Thread | None = None

    @property
    def registry(self) -> PackRegistry:
        return self._registry or get_registry()

    def _save(self, job: PackJob) -> None:
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        (self.jobs_dir / f"{job.id}.json").write_text(job.model_dump_json(), encoding="utf-8")

    def get(self, job_id: str) -> PackJob | None:
        with self._lock:
            if job_id in self._jobs:
                return self._jobs[job_id].model_copy(deep=True)
        if not job_id.isalnum():
            return None
        try:
            job = PackJob.model_validate_json((self.jobs_dir / f"{job_id}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if job.status in ("queued", "running"):
            job.status, job.error = "failed", job.error or "interrupted: the backend restarted"
        return job

    def list(self, limit: int = 50) -> list[PackJob]:
        if not self.jobs_dir.is_dir():
            return []
        files = sorted(self.jobs_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]
        return [j for p in files if (j := self.get(p.stem))]

    def _note(self, job_id: str, text: str, **fields) -> None:
        with self._lock:
            job = self._jobs[job_id]
            for k, v in fields.items():
                setattr(job, k, v)
            if text:
                job.log.append({"t": time.time(), "text": text})
                log.info("[pack job %s] %s", job_id, text)
            job.updated_at = now()
            self._save(job)

    def submit(self, kind: str, pack: str, target: str, wait: bool = False) -> PackJob:
        t = now()
        job = PackJob(id=uuid.uuid4().hex[:12], kind=kind, pack=pack, target=target, created_at=t, updated_at=t)
        with self._lock:
            self._jobs[job.id] = job
            self._save(job)
        if wait:
            self._run(job.id)
            return self.get(job.id)
        self._queue.put(job.id)
        if not self._worker or not self._worker.is_alive():
            self._worker = threading.Thread(target=self._drain, daemon=True, name="pack-jobs")
            self._worker.start()
        return job.model_copy(deep=True)

    def _drain(self) -> None:
        while True:
            job_id = self._queue.get()
            try:
                self._run(job_id)
            finally:
                self._queue.task_done()

    def _run(self, job_id: str) -> None:
        job = self._jobs[job_id]
        self._note(job_id, "", status="running")
        work = Path(tempfile.mkdtemp(prefix="are-pack-"))
        try:
            result = self._runtime(job) if job.kind == "runtime" else self._tests(job, work)
            self._note(job_id, "Done", status="done", result=result)
        except Exception as e:  # recorded on the job
            log.exception("pack job %s failed", job_id)
            self._note(job_id, f"Failed: {str(e)[:600]}", status="failed", error=str(e)[:1000])
        finally:
            shutil.rmtree(work, ignore_errors=True)
            with self._lock:
                self._jobs.pop(job_id, None)

    def _runtime(self, job: PackJob) -> dict:
        rt = self.registry.runtime(job.pack, job.target)
        if not rt:
            raise ValueError(f"unknown runtime {job.pack}/{job.target}")
        self.registry.set_runtime_state(rt, status="building", hash=rt.hash, job=job.id)
        try:
            res, record, content = runtimes.build(rt, log_fn=lambda m: self._note(job.id, m))
        except Exception as e:
            self.registry.set_runtime_state(rt, status="failed", error=str(e)[:500])
            raise
        summary = {"status": res.status, "image": res.image, "notes": res.notes[-6:], "smoke": res.smoke,
                   "repairs": res.repairs, "duration_s": res.duration_s}
        if res.status != "built":
            self.registry.set_runtime_state(rt, status="failed", error="; ".join(res.notes[-2:])[:500])
            raise RuntimeError(f"build {res.status}: {'; '.join(res.notes[-2:])[:500]}")
        self.registry.set_runtime_state(rt, status="built", hash=rt.hash, image=res.image, content=content,
                                        assets=record, lockfile=res.lockfile, built_at=now(), duration_s=res.duration_s,
                                        error=None)        # an earlier failure no longer applies
        self._note(job.id, f"Built {res.image} in {res.duration_s:.0f} s")
        # a freshly built runtime: check its tools straight away
        pack = self.registry.packs()[job.pack]
        for tool in [t for t in pack.tools.values() if t.spec.runtime == rt.spec.id]:
            r = tools.test_tool(self.registry, tool, Path(tempfile.mkdtemp(prefix="are-pack-")), log_fn=lambda m: self._note(job.id, m))
            summary.setdefault("tests", {})[tool.spec.id] = r["status"]
        return summary

    def _tests(self, job: PackJob, work: Path) -> dict:
        pack = self.registry.packs().get(job.pack)
        if not pack:
            raise ValueError(f"unknown pack {job.pack}")
        chosen = list(pack.tools.values()) if job.target == "*" else [pack.tools[job.target]]
        out = {}
        for tool in chosen:
            try:
                out[tool.spec.id] = tools.test_tool(self.registry, tool, work / tool.spec.id, log_fn=lambda m: self._note(job.id, m))["status"]
            except tools.ToolError as e:
                self._note(job.id, f"{tool.key}: {e}")
                out[tool.spec.id] = "skipped"
        return out


_jobs: PackJobs | None = None


def get_jobs() -> PackJobs:
    global _jobs
    if _jobs is None:
        _jobs = PackJobs()
    return _jobs
