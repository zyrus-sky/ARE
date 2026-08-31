"""Typed data artifacts — mirrors packages/types/src/data.ts."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel

DataTypeName = Literal[
    "Table", "Raster", "Volume", "Image2D", "LabelMap", "Detections", "Geometry",
    "TimeSeries", "Sequence", "Structure", "Audio", "Document", "EntityRef",
]


class DataRef(BaseModel):
    """A stored artifact; ``id`` is the sha256 of the file content, ``meta`` the type's metadata sidecar."""

    id: str
    type: DataTypeName
    uri: str
    meta: dict[str, Any]
    produced_by: str | None = None
