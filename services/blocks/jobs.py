"""Build jobs: turn an intake job's Readiness Report into a sandboxed container build (P2).

Builds run one at a time (they are memory- and bandwidth-heavy) in a background worker thread and
are persisted as JSON under data/blocks/builds/. A build's stages follow the progress lines the container builder
logs for its block (services/sandbox/container/builder.py is not changed for this).
"""

from __future__ import annotations

import logging
import queue
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from services.blocks import stages
from services.common.are_types import BuildJob, IntakeJob
from services.sandbox.container.builder import BuildRequest, ContainerBuilder

log = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_BUILDS_DIR = _PROJECT_ROOT / "data" / "blocks" / "builds"


class BuildRequestError(ValueError):
    pass


BUILD_STAGES = (("source", "Getting the code at the pinned commit"), ("install", "Installing dependencies"),
                ("check", "Weights, safety scan and import test"))
_ATTEMPT = re.compile(r"attempt (\d+) on (\S+): installing (\d+) requirement")


class _Progress(logging.Handler):
    """Moves a build's stages on from the builder's log lines for its block ("[block-id] attempt 1 on …")."""

    def __init__(self, block_id: str, step: Callable[[str, str | None], None]):
        super().__init__(logging.INFO)
        self.prefix, self.step = f"[{block_id}] ", step

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = record.getMessage()
        except Exception:
            return
        if not msg.startswith(self.prefix):
            return
        msg = msg[len(self.prefix):]
        if m := _ATTEMPT.match(msg):
            self.step("install", f"attempt {m[1]} on {m[2]}, {m[3]} requirement{'s' * (m[3] != '1')}")
        elif msg.startswith("repair: "):
            self.step("install", "repairing: " + msg[8:200])
        elif "rebuilding on" in msg:
            self.step("install", msg[:200])
        elif msg.startswith("dependencies installed"):
            self.step("check", None)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def request_from_intake(job: IntakeJob, gpu: bool = False) -> BuildRequest:
    """Map a finished intake job to a build: pinned repo, the authors' own open weights, readiness-named hosts."""
    r = job.readiness
    if job.status != "done" or r is None:
        raise BuildRequestError("the intake job has not finished")
    if r.code.status != "found" or not r.code.items:
        raise BuildRequestError("no code repository was found for this paper")
    repo = r.code.items[0]
    if not repo.commit:
        raise BuildRequestError("the repository commit could not be pinned; retry the intake")
    weights = [w.uri for w in r.weights.items
               if not w.gated and not w.found_via.startswith("third-party") and w.host != "gdrive"]
    block_id = re.sub(r"[^a-z0-9]+", "-", f"{repo.owner}-{repo.repo}".lower()).strip("-")
    return BuildRequest(block_id=block_id, repo_url=repo.url, commit=repo.commit, weights=weights, gpu=gpu)


class BuildJobStore:
    def __init__(self, builds_dir: Path = DEFAULT_BUILDS_DIR,
                 builder_factory: Callable[[], ContainerBuilder] = ContainerBuilder):
        self.builds_dir = builds_dir
        self.builder_factory = builder_factory
        self._jobs: dict[str, BuildJob] = {}
        self._lock = threading.Lock()
        self._queue: "queue.Queue[str]" = queue.Queue()
        self._requests: dict[str, BuildRequest] = {}
        self._worker: threading.Thread | None = None

    def _save(self, job: BuildJob) -> None:
        job.updated_at = _now()
        try:
            self.builds_dir.mkdir(parents=True, exist_ok=True)
            (self.builds_dir / f"{job.id}.json").write_text(job.model_dump_json(indent=2), encoding="utf-8")
        except OSError as e:
            log.warning("Could not persist build %s: %s", job.id, e)

    def get(self, job_id: str) -> BuildJob | None:
        with self._lock:
            if job_id in self._jobs:
                return self._jobs[job_id].model_copy(deep=True)
        if not job_id.isalnum():
            return None
        path = self.builds_dir / f"{job_id}.json"
        return BuildJob.model_validate_json(path.read_text(encoding="utf-8")) if path.exists() else None

    def list(self, intake_job_id: str | None = None, limit: int = 50) -> list[BuildJob]:
        jobs: dict[str, BuildJob] = {}
        if self.builds_dir.exists():
            for p in sorted(self.builds_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[: limit * 2]:
                try:
                    j = BuildJob.model_validate_json(p.read_text(encoding="utf-8"))
                    jobs[j.id] = j
                except ValueError:
                    continue
        with self._lock:
            jobs.update({k: v.model_copy(deep=True) for k, v in self._jobs.items()})
        out = [j for j in jobs.values() if intake_job_id in (None, j.intake_job_id)]
        return sorted(out, key=lambda j: j.created_at, reverse=True)[:limit]

    def submit(self, intake: IntakeJob, gpu: bool = False, wait: bool = False) -> BuildJob:
        req = request_from_intake(intake, gpu)
        job = BuildJob(id=uuid.uuid4().hex[:12], intake_job_id=intake.id, block_id=req.block_id, repo_url=req.repo_url,
                       commit=req.commit, weights=req.weights, gpu=gpu, created_at=_now(), updated_at=_now(),
                       stages=stages.new(*BUILD_STAGES))
        with self._lock:
            self._jobs[job.id] = job
        self._save(job)
        if wait:
            self._run(job.id, req)
        else:
            self._requests[job.id] = req
            self._queue.put(job.id)
            self._ensure_worker()
        return self.get(job.id)

    def _ensure_worker(self) -> None:
        with self._lock:
            if self._worker and self._worker.is_alive():
                return
            self._worker = threading.Thread(target=self._drain, daemon=True, name="block-builds")
            self._worker.start()

    def _drain(self) -> None:
        """Long-lived worker: one build at a time, in submission order."""
        while True:
            job_id = self._queue.get()
            self._run(job_id, self._requests.pop(job_id))

    def _update(self, job_id: str, **fields) -> None:
        with self._lock:
            job = self._jobs[job_id]
            for k, v in fields.items():
                setattr(job, k, v)
            self._save(job)

    def _step(self, job_id: str, key: str, detail: str | None) -> None:
        with self._lock:
            job = self._jobs[job_id]
            stages.advance(job.stages, key, detail)
            self._save(job)

    def _run(self, job_id: str, req: BuildRequest) -> None:
        self._update(job_id, status="running")
        self._step(job_id, "source", req.commit[:12])
        builder_log = logging.getLogger("services.sandbox.container.builder")
        progress = _Progress(req.block_id, lambda key, detail: self._step(job_id, key, detail))
        level = builder_log.level
        builder_log.addHandler(progress)
        if not builder_log.isEnabledFor(logging.INFO):
            builder_log.setLevel(logging.INFO)
        try:
            result = self.builder_factory().build(req)
            with self._lock:
                stages.finish(self._jobs[job_id].stages, result.status == "built",
                              "; ".join(result.notes[-2:])[:300] or result.status)
            self._update(job_id, status=result.status, result=result.to_dict())
        except Exception as e:  # never let a build take the API down
            log.exception("Build %s failed", job_id)
            with self._lock:
                stages.finish(self._jobs[job_id].stages, False, f"{type(e).__name__}: {e}"[:300])
            self._update(job_id, status="failed", error=f"{type(e).__name__}: {e}")
        finally:
            builder_log.removeHandler(progress)
            builder_log.setLevel(level)


_store: BuildJobStore | None = None


def get_store() -> BuildJobStore:
    global _store
    if _store is None:
        _store = BuildJobStore()
    return _store
