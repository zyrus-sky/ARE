"""The core object types (implementation_plan.md §5) and what kind of data each property holds.

A property's type is a data type (packages/types/src/data.ts: Image2D, Volume, Raster, Geometry, Structure, …; its value
is a folder of such files), ``Dataset`` (its value is a dataset id in the catalog), or a plain value: string, number,
boolean, date, url. Data-typed properties are what lets an object feed a block or tool (services/objects/actions.py).
"""

from __future__ import annotations

from services.blocks import adapter

PLAIN = ("string", "number", "boolean", "date", "url")

# name: (label, [(property, type, doc)], [(link, to type)])
CORE_TYPES: dict[str, tuple[str, list[tuple[str, str, str]], list[tuple[str, str]]]] = {
    "Place": ("Place", [("lat", "number", "latitude"), ("lon", "number", "longitude"), ("country", "string", "")], []),
    "Site": ("Site", [("lat", "number", "latitude of its centre"), ("lon", "number", "longitude of its centre"),
                      ("area", "Geometry", "its outline (GeoJSON files)"), ("imagery", "Raster", "images of the site"),
                      ("start", "date", "start of the period studied"), ("end", "date", "end of the period studied")],
             [("located_in", "Place")]),
    "Facility": ("Facility", [("address", "string", ""), ("lat", "number", ""), ("lon", "number", "")],
                 [("operated_by", "Organization"), ("located_at", "Site")]),
    "Organization": ("Organization", [("website", "url", ""), ("country", "string", "")], []),
    "Product": ("Product", [("url", "url", "its page"), ("brand", "string", ""), ("photos", "Image2D", "")],
                [("manufactured_by", "Organization")]),
    "Person": ("Person", [("affiliation", "string", ""), ("orcid", "string", "")], [("member_of", "Organization")]),
    "Document": ("Document (paper)", [("title", "string", ""), ("year", "number", ""), ("doi", "string", ""),
                                      ("arxiv", "string", ""), ("url", "url", ""), ("code", "url", "its code repository")],
                 [("about", "Site")]),
    "Dataset": ("Dataset", [("data", "Dataset", "the dataset in the catalog")], [("derived_from", "Dataset")]),
    "Study": ("Study (scan)", [("modality", "string", "CT, MR, US, …"), ("volumes", "Volume", "the scans (NIfTI)"),
                               ("images", "Image2D", "2-D images"), ("masks", "LabelMap", "segmentations")],
              [("of", "Person")]),
    "Sample": ("Sample", [("collected", "date", ""), ("location", "string", "")], [("from_site", "Site")]),
    "Structure": ("Structure (molecule)", [("pdb_id", "string", ""), ("file", "Structure", "PDB / mmCIF files")], []),
    "CelestialObject": ("Celestial object", [("ra", "number", "right ascension (degrees)"), ("dec", "number", "declination (degrees)")], []),
}


def type_defs() -> list[dict]:
    return [{"name": n, "label": label, "declared_by": "core",
             "properties": [{"name": p, "type": t, "doc": d} for p, t, d in props],
             "links": [{"name": ln, "to_type": to, "cardinality": "many"} for ln, to in links]}
            for n, (label, props, links) in CORE_TYPES.items()]


def property_type(object_type: str, name: str, value=None) -> str:
    """The declared type of a property, or one inferred from its value."""
    for p, t, _ in CORE_TYPES.get(object_type, ("", [], []))[1]:
        if p == name:
            return t
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str) and value.startswith(("http://", "https://")):
        return "url"
    return "string"


def supplies(type_: str | None) -> tuple[str, str | None] | None:
    """(port kind, data type) a property of this type can feed, or None for plain values."""
    if not type_ or type_ in PLAIN:
        return None
    if type_ == "Dataset":
        return ("table", None)
    if type_ in adapter.ALL_TYPES:
        return (adapter.port_kind(type_), type_)
    return None
