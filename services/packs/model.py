"""Domain packs (implementation_plan.md §13): manifests for packs, runtimes, tools and templates."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

ToolParamType = Literal["int", "float", "bool", "string", "text", "enum", "column", "columns"]
DataType = Literal["Table", "Raster", "Volume", "Image2D", "LabelMap", "Detections", "Geometry",
                   "TimeSeries", "Sequence", "Structure", "Audio", "Document", "EntityRef"]
IDENT = r"^[a-z][a-z0-9_]{0,63}$"


class Reference(BaseModel):
    """A citation for a method or a model (shown in the UI and in reports)."""
    text: str
    url: str | None = None


class Asset(BaseModel):
    """A model file downloaded on the host into the runtime's source folder (never executed on the host)."""
    to: str                                   # folder inside the image, relative to /opt/block/src
    url: str | None = None                    # a direct https file (a .zip with unzip=true is extracted)
    hf: str | None = None                     # a Hugging Face repo id
    files: list[str] = Field(default_factory=list)   # files of the HF repo to fetch
    revision: str = "main"
    unzip: bool = False
    sha256: str | None = None                 # pinned hash for url assets (checked when given)


class ModelInfo(BaseModel):
    name: str
    source: str
    license: str
    notes: str = ""


class RuntimeSpec(BaseModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9-]{0,40}$")
    description: str
    language: Literal["python", "r"] = "python"
    requirements: list[str] = Field(default_factory=list)   # pip requirements (Python runtimes)
    imports: list[str] = Field(default_factory=list)        # what the build's smoke test must import (Python runtimes)
    r_packages: list[str] = Field(default_factory=list)     # CRAN packages, "name" or "name (>= version)" (R runtimes)
    cran_snapshot: str = Field(default="latest", pattern=r"^(latest|\d{4}-\d{2}-\d{2})$")   # Posit Package Manager date
    assets: list[Asset] = Field(default_factory=list)
    models: list[ModelInfo] = Field(default_factory=list)


class ToolPort(BaseModel):
    name: str = Field(pattern=IDENT)
    type: DataType
    doc: str = ""
    optional: bool = False


class ToolParam(BaseModel):
    name: str = Field(pattern=IDENT)
    type: ToolParamType
    label: str = ""
    default: Any = None
    choices: list[str] | None = None
    min: float | None = None
    max: float | None = None
    port: str | None = None                   # column / columns: which input's columns to offer
    required: bool = False
    doc: str = ""


class ToolSpec(BaseModel):
    id: str = Field(pattern=IDENT)
    name: str
    description: str
    runtime: str
    language: Literal["python", "r"] = "python"
    entry: str = "main.py"
    inputs: list[ToolPort] = Field(default_factory=list)
    outputs: list[ToolPort]
    params: list[ToolParam] = Field(default_factory=list)
    references: list[Reference] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)


class TemplateTarget(BaseModel):
    node: str
    param: str
    as_list: bool = False                     # put a single value into a list parameter (e.g. one covariate)


class TemplateInput(BaseModel):
    key: str = Field(pattern=IDENT)
    label: str
    kind: Literal["dataset", "folder", "column", "columns", "number", "text", "select"]
    targets: list[TemplateTarget]
    from_input: str | None = None             # column(s): the dataset input whose columns to offer
    data_type: str | None = None              # folder: what the files are
    default: Any = None
    choices: list[str] | None = None
    help: str = ""
    required: bool = True


class TemplateSpec(BaseModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_.-]{0,80}$")         # "<pack id>.<name>"; pack ids may contain dashes
    name: str
    description: str
    category: str = ""
    inputs: list[TemplateInput]
    graph: dict[str, Any]
    answer: list[str] = Field(default_factory=list)
    references: list[Reference] = Field(default_factory=list)

    @field_validator("graph")
    @classmethod
    def _graph(cls, g: dict) -> dict:
        if not isinstance(g.get("nodes"), list) or not isinstance(g.get("edges"), list):
            raise ValueError("graph needs nodes and edges")
        return g


class PackSpec(BaseModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9-]{0,40}$")
    name: str
    version: str
    domain: str
    description: str
    icon: str = "📦"
    color: str = "#94a3b8"
    license: str = ""
    playbook: str | None = None
    gated_models: list[ModelInfo] = Field(default_factory=list)   # listed for the user; never fetched
