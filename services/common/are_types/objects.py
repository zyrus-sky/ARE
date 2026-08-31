"""Research Objects — mirrors packages/types/src/object.ts."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

CORE_OBJECT_TYPES = (
    "Place", "Site", "Facility", "Organization", "Product", "Person",
    "Document", "Dataset", "Study", "Sample", "Structure", "CelestialObject",
)


class ObjectTypeDef(BaseModel):
    name: str
    label: str
    icon: str | None = None
    properties: list[dict[str, str]] = Field(default_factory=list)
    links: list[dict[str, str]] = Field(default_factory=list)
    declared_by: str = "core"


class Provenance(BaseModel):
    kind: Literal["user", "block_run", "connector", "import"]
    run_id: str | None = None
    block_id: str | None = None
    source: str | None = None
    at: str


class PropertyValue(BaseModel):
    value: Any
    provenance: Provenance


class ResearchObject(BaseModel):
    id: str
    type: str
    label: str
    properties: dict[str, PropertyValue] = Field(default_factory=dict)
    created_at: str


class ObjectLink(BaseModel):
    id: str
    type: str
    from_: str = Field(alias="from")
    to: str
    provenance: Provenance

    model_config = {"populate_by_name": True}
