"""Run phase: execute a command inside a built block image with the run policy (no network,
read-only root, no capabilities, unprivileged user, resource limits, only /in and /out mounted)."""

from __future__ import annotations

import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path

from services.sandbox.container import policy
from services.sandbox.container.policy import Mount, RunSpec
from services.sandbox.container.runtime import DockerCLI

try:
    from telemetry.tracer import trace_span
except ImportError:  # pragma: no cover
    from contextlib import contextmanager

    @contextmanager
    def trace_span(name, attributes=None):
        yield {}

MAX_OUTPUT_CHARS = 200_000


@dataclass
class RunResult:
    status: str        # ok | error | timeout | killed | unavailable
    exit_code: int
    stdout: str
    stderr: str
    duration_s: float

    def to_dict(self) -> dict:
        return asdict(self)


def run_in_block(image: str, command: list[str], inputs_dir: Path | None, outputs_dir: Path | None,
                 limits: policy.Limits = policy.RUN_LIMITS, gpu: bool = False,
                 docker: DockerCLI | None = None, workdir: str = "/opt/block/src") -> RunResult:
    docker = docker or DockerCLI()
    if not docker.available():
        return RunResult("unavailable", -1, "", "No container engine is running", 0.0)
    mounts = []
    if inputs_dir is not None:
        mounts.append(Mount(Path(inputs_dir).resolve(), "/in", read_only=True))
    if outputs_dir is not None:
        Path(outputs_dir).mkdir(parents=True, exist_ok=True)
        mounts.append(Mount(Path(outputs_dir).resolve(), "/out", read_only=False))
    name = f"are-run-{uuid.uuid4().hex[:10]}"
    args = policy.run_args(RunSpec(image=image, command=command, name=name, mounts=mounts, limits=limits, workdir=workdir,
                                   gpu=gpu and docker.gpu_available()), engine=docker.engine)
    t0 = time.monotonic()
    with trace_span("sandbox.container.run", {"image": image, "gpu": gpu}):
        r = docker(args, timeout=limits.timeout_s)
        if r.timed_out:
            docker(["kill", name], timeout=30)
            docker.remove(name)
            status, code = "timeout", 124
        elif r.code == 137:
            status, code = "killed", 137  # OOM or SIGKILL
        else:
            status, code = ("ok" if r.code == 0 else "error"), r.code
    return RunResult(status, code, r.out[-MAX_OUTPUT_CHARS:], r.err[-MAX_OUTPUT_CHARS:], round(time.monotonic() - t0, 2))
