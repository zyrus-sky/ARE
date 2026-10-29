"""Intake jobs: run S1 (resolve), S1b (web research, only for gaps) and S2 (Method Card) in a background
thread, persisting each job as JSON."""

from __future__ import annotations

import logging
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from services.common.are_types import IntakeJob
from services.intake.llm import Extractor, get_extractor
from services.intake.agy import AgyError
from services.intake.method_card import _sources_prompt, build_method_card
from services.intake.research import WebResearcher, gaps
from services.intake.resolver import Resolver

try:
    from telemetry.tracer import trace_span
except ImportError:  # pragma: no cover
    from contextlib import contextmanager

    @contextmanager
    def trace_span(name, attributes=None):
        yield {}

log = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_JOBS_DIR = _PROJECT_ROOT / "data" / "intake" / "jobs"
MAX_JOBS_IN_MEMORY = 200
MAX_SOURCE_CHARS = 200_000     # paper, README and code text kept for the Canvas assistant


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class IntakeJobStore:
    def __init__(
        self,
        jobs_dir: Path = DEFAULT_JOBS_DIR,
        resolver_factory: Callable[[], Resolver] = Resolver,
        extractor_factory: Callable[[], Extractor | None] = get_extractor,
        researcher_factory: Callable[[], WebResearcher | None] = WebResearcher.create,
    ):
        self.jobs_dir = jobs_dir
        self.resolver_factory = resolver_factory
        self.extractor_factory = extractor_factory
        self.researcher_factory = researcher_factory
        self._jobs: dict[str, IntakeJob] = {}
        self._lock = threading.Lock()

    # ─── persistence ──────────────────────────────────────────────────────

    def _save(self, job: IntakeJob) -> None:
        job.updated_at = _now()
        try:
            self.jobs_dir.mkdir(parents=True, exist_ok=True)
            (self.jobs_dir / f"{job.id}.json").write_text(job.model_dump_json(indent=2), encoding="utf-8")
        except OSError as e:
            log.warning("Could not persist intake job %s: %s", job.id, e)

    def get(self, job_id: str) -> IntakeJob | None:
        with self._lock:
            if job_id in self._jobs:
                return self._jobs[job_id].model_copy(deep=True)
        if not job_id.isalnum():
            return None
        path = self.jobs_dir / f"{job_id}.json"
        if path.exists():
            return IntakeJob.model_validate_json(path.read_text(encoding="utf-8"))
        return None

    def list(self, limit: int = 50) -> list[IntakeJob]:
        jobs: dict[str, IntakeJob] = {}
        if self.jobs_dir.exists():
            for p in sorted(self.jobs_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]:
                try:
                    j = IntakeJob.model_validate_json(p.read_text(encoding="utf-8"))
                    jobs[j.id] = j
                except ValueError:
                    continue
        with self._lock:
            jobs.update({k: v.model_copy(deep=True) for k, v in self._jobs.items()})
        return sorted(jobs.values(), key=lambda j: j.created_at, reverse=True)[:limit]

    # ─── the text intake read (for the Canvas assistant) ────────────────────

    def _sources_path(self, job_id: str) -> Path:
        return self.jobs_dir / f"{job_id}.sources.txt"

    def _save_sources(self, job_id: str, bundle) -> None:
        try:
            text, _ = _sources_prompt(bundle, MAX_SOURCE_CHARS)
            if text.strip():
                self.jobs_dir.mkdir(parents=True, exist_ok=True)
                self._sources_path(job_id).write_text(text, encoding="utf-8")
        except Exception as e:  # the job itself does not depend on this copy
            log.warning("Could not keep the source text of intake job %s: %s", job_id, e)

    def paper_text(self, job_id: str, refetch: bool = False) -> str | None:
        """The paper (LaTeX or PDF text), README and code text intake read for this job. Jobs from before this was
        kept are resolved again when ``refetch`` (links only: an uploaded PDF is not stored)."""
        if not job_id.isalnum():
            return None
        try:
            return self._sources_path(job_id).read_text(encoding="utf-8")
        except OSError:
            pass
        job = self.get(job_id)
        if not refetch or not job or job.query == "(uploaded PDF)":
            return None
        self._save_sources(job_id, self.resolver_factory().resolve(job.query, None))
        try:
            return self._sources_path(job_id).read_text(encoding="utf-8")
        except OSError:
            return None

    # ─── running ──────────────────────────────────────────────────────────

    def submit(self, query: str, pdf_bytes: bytes | None = None, wait: bool = False) -> IntakeJob:
        job = IntakeJob(id=uuid.uuid4().hex[:12], query=query or "(uploaded PDF)", created_at=_now(), updated_at=_now())
        with self._lock:
            if len(self._jobs) >= MAX_JOBS_IN_MEMORY:
                oldest = min(self._jobs.values(), key=lambda j: j.created_at)
                self._jobs.pop(oldest.id, None)
            self._jobs[job.id] = job
        self._save(job)
        t = threading.Thread(target=self._run, args=(job.id, query, pdf_bytes), daemon=True, name=f"intake-{job.id}")
        t.start()
        if wait:
            t.join()
        return self.get(job.id)

    def _update(self, job_id: str, fn: Callable[[IntakeJob], None]) -> None:
        with self._lock:
            job = self._jobs[job_id]
            fn(job)
            self._save(job)

    def _stage(self, job_id: str, name: str, state: str, detail: str | None = None, elapsed: float | None = None) -> None:
        def f(job: IntakeJob):
            for s in job.stages:
                if s.name == name:
                    s.state, s.detail = state, detail
                    if elapsed is not None:
                        s.elapsed_s = round(elapsed, 1)
        self._update(job_id, f)

    def _run(self, job_id: str, query: str, pdf_bytes: bytes | None) -> None:
        self._update(job_id, lambda j: setattr(j, "status", "running"))
        try:
            t0 = time.monotonic()
            self._stage(job_id, "resolving", "running", "Finding paper, code, weights and licences")
            with trace_span("intake.resolve", {"job_id": job_id}):
                bundle = self.resolver_factory().resolve(query, pdf_bytes)
            report = bundle.report
            summary = f"{report.verdict}: code {report.code.status}, weights {report.weights.status}"
            self._save_sources(job_id, bundle)
            self._stage(job_id, "resolving", "done", summary, time.monotonic() - t0)
            self._update(job_id, lambda j: setattr(j, "readiness", report))
            self._research(job_id, bundle)

            t1 = time.monotonic()
            if not (report.paper or bundle.scan):
                self._stage(job_id, "understanding", "skipped", "Nothing to read")
            else:
                self._stage(job_id, "understanding", "running", "Reading the paper and repository")
                with trace_span("intake.method_card", {"job_id": job_id}):
                    card = build_method_card(bundle, self.extractor_factory())
                self._update(job_id, lambda j: setattr(j, "method_card", card))
                self._stage(job_id, "understanding", "done", card.extractor, time.monotonic() - t1)
            self._update(job_id, lambda j: setattr(j, "status", "done"))
        except Exception as e:  # a failed job must never take the API down
            log.exception("Intake job %s failed", job_id)
            error = f"{type(e).__name__}: {e}"

            def fail(j: IntakeJob):
                j.status, j.error = "failed", error
                for s in j.stages:
                    if s.state == "running":
                        s.state = "failed"
            self._update(job_id, fail)


    def _research(self, job_id: str, bundle) -> None:
        """S1b: only for gaps in the report; a failure here is recorded and never fails the job."""
        todo = gaps(bundle)
        if not todo:
            self._stage(job_id, "researching", "skipped", "Nothing missing")
            return
        researcher = self.researcher_factory()
        if researcher is None:
            self._stage(job_id, "researching", "skipped", "Web research off (needs agy; ARE_INTAKE_RESEARCH)")
            return
        t0 = time.monotonic()
        self._stage(job_id, "researching", "running", "Searching the web for " + ", ".join(t.split(":")[0] for t in todo))
        try:
            with trace_span("intake.research", {"job_id": job_id, "gaps": len(todo)}):
                findings = researcher.research(bundle, todo)
        except AgyError as e:
            self._stage(job_id, "researching", "failed", str(e)[:300], time.monotonic() - t0)
            return
        bundle.report.web_findings = findings
        self._update(job_id, lambda j: setattr(j, "readiness", bundle.report))
        verified = sum(f.verified for f in findings)
        self._stage(job_id, "researching", "done", f"{verified} of {len(findings)} suggestions verified on their source page",
                    time.monotonic() - t0)


_store: IntakeJobStore | None = None


def get_store() -> IntakeJobStore:
    global _store
    if _store is None:
        _store = IntakeJobStore()
    return _store
