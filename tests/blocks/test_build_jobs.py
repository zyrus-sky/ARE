"""Build jobs (services/blocks): intake → build request mapping, job lifecycle, HTTP API. No Docker needed."""

from __future__ import annotations

import time

import pytest

from services.blocks.jobs import BuildJobStore, BuildRequestError, request_from_intake
from services.common.are_types import IntakeJob, ReadinessReport, RepoRef, WeightRef
from services.sandbox.container.builder import BuildResult

SHA = "b" * 40


def _intake(commit: str | None = SHA, status: str = "done") -> IntakeJob:
    r = ReadinessReport(query="x")
    r.code.status = "found"
    r.code.items = [RepoRef(url="https://github.com/Acme/Seg_Model", owner="Acme", repo="Seg_Model", commit=commit, found_via="paper")]
    r.weights.items = [
        WeightRef(uri="hf://acme/seg", host="huggingface", found_via="Hugging Face model citing the paper"),
        WeightRef(uri="hf://acme/gated", host="huggingface", gated=True, found_via="link"),
        WeightRef(uri="hf://someone/finetune", host="huggingface", found_via="third-party Hugging Face model citing the paper"),
        WeightRef(uri="https://drive.google.com/x", host="gdrive", found_via="link"),
        WeightRef(uri="s3://bucket/models/", host="other", found_via="link"),
    ]
    return IntakeJob(id="intake1", query="x", status=status, readiness=r, created_at="t", updated_at="t")


def test_request_uses_pinned_commit_and_only_open_official_weights():
    req = request_from_intake(_intake())
    assert (req.repo_url, req.commit, req.block_id) == ("https://github.com/Acme/Seg_Model", SHA, "acme-seg-model")
    assert req.weights == ["hf://acme/seg", "s3://bucket/models/"]


@pytest.mark.parametrize("job,msg", [
    (_intake(status="running"), "not finished"),
    (_intake(commit=None), "could not be pinned"),
])
def test_request_rejects_unbuildable_intakes(job, msg):
    with pytest.raises(BuildRequestError, match=msg):
        request_from_intake(job)


class FakeBuilder:
    def __init__(self, status="built"):
        self.status, self.requests = status, []

    def build(self, req):
        self.requests.append(req)
        return BuildResult(status=self.status, image=f"are-block/{req.block_id}:{req.commit[:12]}" if self.status == "built" else None,
                           hosts=[{"host": "pypi.org", "allowed": True, "count": 3, "reason": None}])


def test_job_lifecycle_and_persistence(tmp_path):
    fake = FakeBuilder()
    store = BuildJobStore(builds_dir=tmp_path, builder_factory=lambda: fake)
    job = store.submit(_intake(), wait=True)
    assert job.status == "built" and job.result["image"] == f"are-block/acme-seg-model:{SHA[:12]}"
    assert BuildJobStore(builds_dir=tmp_path).get(job.id).status == "built"
    assert [j.id for j in store.list("intake1")] == [job.id]
    assert store.get("../x") is None


def test_background_queue_runs_builds_in_order(tmp_path):
    fake = FakeBuilder()
    store = BuildJobStore(builds_dir=tmp_path, builder_factory=lambda: fake)
    ids = [store.submit(_intake()).id for _ in range(3)]
    for _ in range(100):
        if all(store.get(i).status == "built" for i in ids):
            break
        time.sleep(0.05)
    assert [store.get(i).status for i in ids] == ["built"] * 3
    assert len(fake.requests) == 3


def test_builder_crash_is_captured(tmp_path):
    class Boom:
        def build(self, req):
            raise RuntimeError("docker exploded")
    job = BuildJobStore(builds_dir=tmp_path, builder_factory=Boom).submit(_intake(), wait=True)
    assert job.status == "failed" and "docker exploded" in job.error


@pytest.fixture
def client(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from services.blocks import api, jobs
    from services.intake import jobs as intake_jobs

    monkeypatch.setattr(jobs, "_store", BuildJobStore(builds_dir=tmp_path / "b", builder_factory=lambda: FakeBuilder()))

    class IntakeStore:
        def get(self, job_id):
            return _intake() if job_id == "intake1" else (_intake(commit=None) if job_id == "nocommit" else None)

    monkeypatch.setattr(intake_jobs, "_store", IntakeStore())

    class OfflineEngine:  # /status must not probe the real container engine in a unit test
        exe, engine = "podman", "podman"

        def available(self, retries=1):
            return False
    monkeypatch.setattr(api, "DockerCLI", OfflineEngine)
    app = FastAPI()
    app.include_router(api.router)
    return TestClient(app)


def test_api_build_and_errors(client):
    res = client.post("/api/blocks/build", json={"intake_job_id": "intake1"})
    assert res.status_code == 202
    build_id = res.json()["id"]
    for _ in range(100):
        body = client.get(f"/api/blocks/builds/{build_id}").json()
        if body["status"] == "built":
            break
        time.sleep(0.05)
    assert body["status"] == "built"
    assert client.post("/api/blocks/build", json={"intake_job_id": "missing"}).status_code == 404
    assert client.post("/api/blocks/build", json={"intake_job_id": "nocommit"}).status_code == 400
    assert client.get("/api/blocks/builds/nope").status_code == 404
    assert set(client.get("/api/blocks/status").json()) == {"container_runtime", "engine", "running", "gpu"}


class LoggingBuilder:
    """Logs progress the way services/sandbox/container/builder.py does, for its block and for another."""

    def __init__(self, status="built"):
        self.status = status

    def build(self, req):
        import logging
        log = logging.getLogger("services.sandbox.container.builder")
        log.info("[other-block] attempt 9 on python:3.9: installing 1 requirement(s) (requirements)")
        log.info("[%s] attempt %d on %s: installing %d requirement(s) (%s)", req.block_id, 1, "python:3.11-slim", 4, "requirements")
        log.info("[%s] repair: pin numpy<2", req.block_id)
        if self.status != "built":
            return BuildResult(status=self.status, notes=["dependency installation failed and no automatic repair applies"])
        log.info("[%s] dependencies installed; fetching %d weight source(s) and scanning", req.block_id, 1)
        return BuildResult(status="built", image="are-block/x:1")


def test_build_stages_follow_the_builders_progress(tmp_path):
    import logging
    builder_log = logging.getLogger("services.sandbox.container.builder")
    level = builder_log.level
    job = BuildJobStore(builds_dir=tmp_path, builder_factory=LoggingBuilder).submit(_intake(), wait=True)
    assert [(s["key"], s["state"]) for s in job.stages] == [("source", "done"), ("install", "done"), ("check", "done")]
    assert job.stages[1]["detail"] == "repairing: pin numpy<2" and job.stages[0]["detail"] == SHA[:12]
    assert builder_log.level == level and not any(type(h).__name__ == "_Progress" for h in builder_log.handlers)

    failed = BuildJobStore(builds_dir=tmp_path, builder_factory=lambda: LoggingBuilder("failed")).submit(_intake(), wait=True)
    assert [s["state"] for s in failed.stages] == ["done", "failed", "skipped"]
    assert "no automatic repair" in failed.stages[1]["detail"]
