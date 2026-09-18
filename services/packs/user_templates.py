"""Templates the user saves from the Canvas (implementation_plan.md §16), next to the templates packs ship.

A template is a pipeline plus inputs: each input names the node parameters it fills. ``infer_inputs`` proposes inputs
from a graph (datasets, folders, and the column parameters downstream of each dataset; numbers, choices and text are
offered unticked). Saved templates live in ``data/packs/templates/`` with ids ``my.<name>`` and are validated with the
same ``TemplateSpec`` model as pack templates.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from services.flow.core import REGISTRY
from services.packs.model import TemplateSpec
from services.packs.registry import get_registry

ROOT: Path | None = None          # tests set it; otherwise the registry's data folder (data/packs/templates)
PREFIX = "my."
PACK = {"id": "my", "name": "My templates", "icon": ""}
MAX_TEMPLATES = 500


def _key(text: str) -> str:
    k = re.sub(r"[^a-z0-9_]+", "_", text.lower()).strip("_")[:60]
    return k if k and k[0].isalpha() else f"in_{k}"[:60]


def _upstream_dataset(node_id: str, edges: list[dict], kinds: dict[str, str]) -> str | None:
    """The nearest dataset_source upstream of a node (breadth first), if any."""
    frontier, seen = [node_id], {node_id}
    while frontier:
        nxt = []
        for nid in frontier:
            for e in edges:
                if e.get("target") == nid and e.get("source") not in seen:
                    src = e["source"]
                    if kinds.get(src) == "dataset_source":
                        return src
                    seen.add(src)
                    nxt.append(src)
        frontier = nxt
    return None


def infer_inputs(graph: dict) -> list[dict[str, Any]]:
    """Candidate template inputs, each a TemplateInput plus ``use`` (ticked by default)."""
    nodes = graph.get("nodes") or []
    edges = graph.get("edges") or []
    kinds = {n["id"]: n.get("type", "") for n in nodes}
    out: list[dict[str, Any]] = []
    keys: set[str] = set()
    dataset_input: dict[str, str] = {}

    def add(base: str, **fields) -> str:
        key, k = _key(base), 2
        while key in keys:
            key, k = f"{_key(base)[:56]}_{k}", k + 1
        keys.add(key)
        out.append({"key": key, "help": "", "required": True, "from_input": None, "data_type": None, "choices": None,
                    **fields})
        return key

    sources = [n for n in nodes if n.get("type") == "dataset_source"]
    for n in sources:
        label = (n.get("data") or {}).get("label") or "Dataset"
        params = (n.get("data") or {}).get("params") or {}
        dataset_input[n["id"]] = add(f"{n['id']}_dataset" if len(sources) > 1 else "dataset",
                                     label=label if len(sources) > 1 else "Dataset", kind="dataset",
                                     targets=[{"node": n["id"], "param": "dataset", "as_list": False}],
                                     default=params.get("dataset"), use=True)
    for n in nodes:
        typ, data = n.get("type", ""), n.get("data") or {}
        spec = REGISTRY.get(typ)
        if not spec or typ == "dataset_source":
            continue
        params = data.get("params") or {}
        label = data.get("label") or spec.label
        for p in spec.params:
            value = params.get(p.key, p.default)
            target = [{"node": n["id"], "param": p.key, "as_list": False}]
            if typ == "file_source" and p.key == "folder":
                add(f"{n['id']}_folder", label=f"{label}: folder", kind="folder", targets=target, default=value,
                    data_type=params.get("data_type"), use=True)
            elif p.type in ("column", "columns"):
                src = _upstream_dataset(n["id"], edges, kinds)
                add(f"{n['id']}_{p.key}", label=f"{label}: {p.label}", kind=p.type, targets=target, default=value,
                    from_input=dataset_input.get(src) if src else None, required=p.required, use=bool(src),
                    help="" if src else "No dataset upstream: the columns cannot be offered as a list")
            elif p.type in ("number", "integer"):
                add(f"{n['id']}_{p.key}", label=f"{label}: {p.label}", kind="number", targets=target, default=value,
                    required=False, use=False, help=p.help)
            elif p.type == "select" and p.options:
                choices = [str(o[0]) if isinstance(o, (list, tuple)) else str(o) for o in p.options]
                add(f"{n['id']}_{p.key}", label=f"{label}: {p.label}", kind="select", targets=target,
                    default=None if value is None else str(value), choices=choices, required=False, use=False, help=p.help)
            elif p.type in ("string", "text"):
                add(f"{n['id']}_{p.key}", label=f"{label}: {p.label}", kind="text", targets=target, default=value,
                    required=False, use=False, help=p.help)
    return out


def _root() -> Path:
    return ROOT or get_registry().data_dir / "templates"


def _path(template_id: str) -> Path:
    if not template_id.startswith(PREFIX) or not re.fullmatch(r"[a-z0-9_]{1,80}", template_id[len(PREFIX):]):
        raise KeyError(template_id)
    return _root() / f"{template_id}.json"


def save(name: str, description: str, category: str, graph: dict, inputs: list[dict], answer: list[str] | None = None,
         template_id: str | None = None) -> TemplateSpec:
    """Validates and stores a template; returns it. Raises ValueError for an invalid one."""
    if not name.strip():
        raise ValueError("give the template a name")
    clean_graph = {
        "nodes": [{"id": n["id"], "type": n["type"], "position": n.get("position") or {"x": 0, "y": 0},
                   "data": {"label": (n.get("data") or {}).get("label"), "params": (n.get("data") or {}).get("params") or {}}}
                  for n in graph.get("nodes") or []],
        "edges": [{k: e.get(k) for k in ("id", "source", "sourceHandle", "target", "targetHandle")} for e in graph.get("edges") or []],
    }
    if not clean_graph["nodes"]:
        raise ValueError("the pipeline is empty")
    unknown = sorted({n["type"] for n in clean_graph["nodes"] if n["type"] not in REGISTRY})
    if unknown:
        raise ValueError(f"unknown node type(s): {', '.join(unknown)}")
    ids = {n["id"]: n for n in clean_graph["nodes"]}
    for i in inputs:
        for t in i.get("targets") or []:
            node = ids.get(t.get("node"))
            if not node or t.get("param") not in {p.key for p in REGISTRY[node["type"]].params}:
                raise ValueError(f"input '{i.get('label') or i.get('key')}' points at a parameter the pipeline does not have")
    tid = template_id or f"{PREFIX}{_key(name)[:70]}"
    if template_id is None:            # a new template never overwrites another one
        base, k = tid, 2
        while _path(tid).exists():
            tid, k = f"{base[:76]}_{k}", k + 1
    spec = TemplateSpec(id=tid, name=name.strip()[:120], description=description.strip()[:1000],
                        category=category.strip()[:60] or "My templates",
                        inputs=[{k: v for k, v in i.items() if k != "use"} for i in inputs], graph=clean_graph,
                        answer=[a for a in answer or [] if a in ids])
    if len(list_all()) >= MAX_TEMPLATES and not _path(tid).exists():
        raise ValueError(f"at most {MAX_TEMPLATES} templates")
    _root().mkdir(parents=True, exist_ok=True)
    tmp = _path(tid).with_suffix(".tmp")
    tmp.write_text(json.dumps(spec.model_dump(), indent=1, default=str), encoding="utf-8")
    tmp.replace(_path(tid))
    return spec


def list_all() -> list[TemplateSpec]:
    out = []
    for f in sorted(_root().glob(f"{PREFIX}*.json")) if _root().is_dir() else []:
        try:
            out.append(TemplateSpec.model_validate_json(f.read_text(encoding="utf-8")))
        except ValueError:
            continue
    return out


def get(template_id: str) -> TemplateSpec | None:
    try:
        return TemplateSpec.model_validate_json(_path(template_id).read_text(encoding="utf-8"))
    except (KeyError, OSError, ValueError):
        return None


def delete(template_id: str) -> bool:
    try:
        _path(template_id).unlink()
        return True
    except (KeyError, OSError):
        return False
