"""Block contract (plugin manifest v3, ``kind: "block"``) — mirrors packages/types/src/block.ts."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from services.common.are_types.data import DataTypeName

TrustLevel = Literal["reproduced", "example", "smoke", "reimplemented", "modified", "unverified"]


class PortSpec(BaseModel):
    name: str
    type: DataTypeName
    constraints: dict[str, Any] = Field(default_factory=dict)
    doc: str | None = None
    optional: bool = False


class ParamSpec(BaseModel):
    name: str
    type: Literal["int", "float", "bool", "string", "enum"]
    default: Any = None
    range: tuple[float, float] | None = None
    choices: list[str] | None = None
    doc: str | None = None
    evidence: str | None = None


class BlockRuntime(BaseModel):
    tier: Literal["container", "wasm", "e2b", "core"]
    image: str | None = None
    gpu: dict[str, float] | None = None
    cpu_fallback: bool = False
    network: Literal["none"] = "none"


class BlockSource(BaseModel):
    paper: dict[str, str] | None = None
    repo: dict[str, str] | None = None
    weights: list[dict[str, str]] = Field(default_factory=list)


class BlockLicense(BaseModel):
    code: str | None = None
    weights: str | None = None
    commercial_use: bool | None = None


class BlockManifest(BaseModel):
    kind: Literal["block"] = "block"
    id: str
    name: str
    version: str
    source: BlockSource
    inputs: list[PortSpec]
    outputs: list[PortSpec]
    params: list[ParamSpec] = Field(default_factory=list)
    runtime: BlockRuntime
    trust: dict[str, str]
    license: BlockLicense
    method_card: str | None = None


class WrapJob(BaseModel):
    """Wrapping a built image as a verified block (S4-S6, services/blocks/wrap.py), re-verifying one, or a further
    check of one on the user's data (services/blocks/checks.py)."""

    id: str
    mode: Literal["wrap", "verify", "check"] = "wrap"
    check: dict[str, Any] | None = None          # mode "check": {kind: l2 | shift | spot, folder, truth, reported}
    image: str
    intake_job_id: str | None = None
    build_id: str | None = None
    block_id: str | None = None
    status: Literal["queued", "running", "done", "failed"] = "queued"
    stage: Literal["queued", "inspecting", "writing", "verifying", "repairing", "registering", "done", "failed"] = "queued"
    attempts: int = 0
    backend: str = ""
    trust: str | None = None
    verification: dict[str, Any] | None = None
    log: list[dict[str, Any]] = Field(default_factory=list)
    stages: list[dict[str, Any]] = Field(default_factory=list)   # services/blocks/stages.py, shown by the Stepper
    error: str | None = None
    created_at: str
    updated_at: str


class BuildJob(BaseModel):
    """A sandboxed S3 build of an intake job's repository (services/blocks/jobs.py)."""

    id: str
    intake_job_id: str
    block_id: str
    status: Literal["queued", "running", "built", "failed", "blocked", "unavailable"] = "queued"
    repo_url: str
    commit: str
    weights: list[str] = Field(default_factory=list)
    gpu: bool = False
    result: dict[str, Any] | None = None
    stages: list[dict[str, Any]] = Field(default_factory=list)   # services/blocks/stages.py, shown by the Stepper
    error: str | None = None
    created_at: str
    updated_at: str
