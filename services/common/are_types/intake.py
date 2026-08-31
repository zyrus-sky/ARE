"""Paper intake models: evidence, Method Card, Readiness Report, intake jobs.

Mirrors packages/types/src/block.ts (implementation_plan.md §3, stages S1–S2).
"""

from __future__ import annotations

from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, Field

from services.common.are_types.block import ParamSpec
from services.common.are_types.data import DataTypeName

T = TypeVar("T")

EvidenceSource = Literal["paper", "readme", "code", "model_card", "metadata"]
Confidence = Literal["high", "medium", "low", "unknown"]


class Evidence(BaseModel):
    source: EvidenceSource
    loc: str
    quote: str
    verified: bool = False


class Evidenced(BaseModel, Generic[T]):
    """A value plus the quotes that support it.

    ``value`` is None unless at least one evidence quote was verified against its source;
    an unverified proposal is kept in ``unverified_value`` so the UI can show it as a guess.
    """

    value: T | None = None
    evidence: list[Evidence] = Field(default_factory=list)
    confidence: Confidence = "unknown"
    unverified_value: T | None = None


class PaperMeta(BaseModel):
    title: str
    authors: list[str] = Field(default_factory=list)
    year: int | None = None
    venue: str | None = None
    abstract: str | None = None
    arxiv_id: str | None = None
    doi: str | None = None
    url: str | None = None
    pdf_url: str | None = None


class RepoRef(BaseModel):
    url: str
    owner: str
    repo: str
    default_branch: str | None = None
    commit: str | None = None
    license: str | None = None
    stars: int | None = None
    found_via: str


class WeightRef(BaseModel):
    uri: str
    host: Literal["huggingface", "github-release", "zenodo", "gdrive", "dropbox", "other"]
    license: str | None = None
    gated: bool = False
    found_via: str


class Availability(BaseModel, Generic[T]):
    status: Literal["found", "missing", "gated", "manual", "unknown"] = "unknown"
    items: list[T] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class PortContract(BaseModel):
    name: str
    type: DataTypeName | None = None
    format: str | None = None
    constraints: dict[str, str] = Field(default_factory=dict)
    preprocessing: list[str] = Field(default_factory=list)


class MetricClaim(BaseModel):
    name: str
    value: str
    dataset: str | None = None
    reference: str | None = None


class EntryPoint(BaseModel):
    path: str
    kind: Literal["cli", "function", "notebook", "docker", "console_script"]
    symbol: str | None = None
    line: int | None = None


class HardwareNeeds(BaseModel):
    gpu_required: bool | None = None
    min_vram_gb: float | None = None
    notes: str | None = None


class MethodCard(BaseModel):
    paper: PaperMeta
    task: Evidenced[str] = Field(default_factory=Evidenced[str])
    modality: Evidenced[str] = Field(default_factory=Evidenced[str])
    inputs: Evidenced[list[PortContract]] = Field(default_factory=Evidenced[list[PortContract]])
    outputs: Evidenced[list[PortContract]] = Field(default_factory=Evidenced[list[PortContract]])
    params: Evidenced[list[ParamSpec]] = Field(default_factory=Evidenced[list[ParamSpec]])
    reported_metrics: Evidenced[list[MetricClaim]] = Field(default_factory=Evidenced[list[MetricClaim]])
    hardware: Evidenced[HardwareNeeds] = Field(default_factory=Evidenced[HardwareNeeds])
    entry_points: Evidenced[list[EntryPoint]] = Field(default_factory=Evidenced[list[EntryPoint]])
    training_data: Evidenced[str] = Field(default_factory=Evidenced[str])
    limitations: Evidenced[list[str]] = Field(default_factory=Evidenced[list[str]])
    extractor: str = "static"


class Licenses(BaseModel):
    code: str | None = None
    weights: str | None = None
    notes: list[str] = Field(default_factory=list)


class ComputeEstimate(BaseModel):
    framework: str | None = None
    gpu_likely: bool | None = None
    est_vram_gb: float | None = None


class WebFinding(BaseModel):
    """A suggestion from S1b web research. ``verified`` means the host fetched ``source_url`` itself and found
    both the quote and ``url`` on it; findings are never used without the user accepting them."""

    kind: Literal["code", "weights", "example_data"]
    url: str
    quote: str
    source_url: str
    verified: bool = False
    note: str | None = None


class ReadinessReport(BaseModel):
    query: str
    paper: PaperMeta | None = None
    code: Availability[RepoRef] = Field(default_factory=Availability[RepoRef])
    weights: Availability[WeightRef] = Field(default_factory=Availability[WeightRef])
    example_data: Availability[str] = Field(default_factory=Availability[str])
    licenses: Licenses = Field(default_factory=Licenses)
    compute: ComputeEstimate = Field(default_factory=ComputeEstimate)
    verdict: Literal["ready", "partial", "blocked"] = "blocked"
    blockers: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    web_findings: list[WebFinding] = Field(default_factory=list)
    elapsed_s: float = 0.0


class IntakeStageStatus(BaseModel):
    name: Literal["resolving", "researching", "understanding"]
    state: Literal["pending", "running", "done", "failed", "skipped"] = "pending"
    detail: str | None = None
    elapsed_s: float | None = None


class IntakeJob(BaseModel):
    id: str
    query: str
    status: Literal["queued", "running", "done", "failed"] = "queued"
    stages: list[IntakeStageStatus] = Field(
        default_factory=lambda: [IntakeStageStatus(name="resolving"), IntakeStageStatus(name="researching"),
                                 IntakeStageStatus(name="understanding")]
    )
    readiness: ReadinessReport | None = None
    method_card: MethodCard | None = None
    error: str | None = None
    created_at: str
    updated_at: str
