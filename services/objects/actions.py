"""Actions on research objects by type matching (implementation_plan.md §5, §22.1 slice 3).

An object offers every paper block and pack tool whose required inputs its properties can fill: a property of the
input's data type (a folder of scans for a ``Volume`` input, a dataset for a table input), directly or through one
converter (the Canvas's own converters, ``/api/flow/converters``). The search is a plain match over the catalog, so it
is exact and cheap; nothing is guessed.

Running an action is a Canvas run: a source node per input (File folder, or Dataset), the converter if one is needed,
then the block or tool. Its outputs come back onto the object as new properties whose provenance names the run:
files are kept under data/objects/files/, tables become datasets in the catalog, small values are stored as they are.
"""

from __future__ import annotations

import logging
import re
import shutil
import threading

from services.objects import types as T
from services.objects.store import ROOT, ObjectError, ObjectStore, get_store, now, provenance

log = logging.getLogger(__name__)
FILES = ROOT / "files"
TRUST_ORDER = ["reproduced", "example", "tested", "smoke", "untested", "unverified", "failed"]
# Connectors: nodes that fetch data for an object from its plain properties ({node param: object property}); offered
# when the object has every property marked required (here: where it is)
_WHERE = {"fills": {"lat": "lat", "lon": "lon", "start": "start", "end": "end"}, "required": ("lat", "lon")}
CONNECTORS: dict[str, dict] = {"stac_search": _WHERE, "eo_index": _WHERE, "eo_change": _WHERE}
_active: set[str] = set()
_lock = threading.Lock()


def _catalog_nodes() -> list:
    from services.flow.core import REGISTRY
    return [s for s in REGISTRY.values()
            if (s.id.startswith("block:") or s.id.startswith("tool:")) and not s.version.endswith("|unbuilt")]


def _converters() -> list[dict]:
    from services.flow.api import converters
    try:
        return converters()
    except Exception:          # the catalog of packs may be unavailable; actions still work without converters
        return []


def _fits(supply: tuple[str, str | None], want_kind: str, want_type: str | None) -> bool:
    kind, dtype = supply
    return kind == want_kind and (want_type is None or dtype is None or dtype == want_type)


def actions_for(obj: dict, nodes: list | None = None, converters: list[dict] | None = None) -> list[dict]:
    """The blocks and tools this object's properties can run, best trusted first."""
    nodes = _catalog_nodes() if nodes is None else nodes
    converters = _converters() if converters is None else converters
    supplies = [(name, s) for name, p in obj["properties"].items() if (s := T.supplies(p.get("type")))]
    out = []
    for spec in nodes:
        required = [p for p in spec.inputs if not p.optional]
        if not required:
            continue
        plan: dict[str, dict] = {}
        for port in required:
            direct = next((name for name, s in supplies if _fits(s, port.type, port.data_type)), None)
            if direct:
                plan[port.id] = {"property": direct}
                continue
            via = next(({"property": name, "converter": c["node"], "in_port": c["in_port"], "out_port": c["out_port"],
                         "converter_label": c["label"]}
                        # only a property whose data type is known goes through a converter (a dataset of sites is
                        # not a table of image paths)
                        for c in converters for name, s in supplies if s[1] is not None
                        and _fits(s, c["from"]["type"], c["from"]["data_type"]) and _fits((c["to"]["type"], c["to"]["data_type"]),
                                                                                          port.type, port.data_type)), None)
            if not via:
                plan = {}
                break
            plan[port.id] = via
        if plan:
            trust = (spec.badge or {}).get("trust") or "unverified"
            out.append({"node": spec.id, "label": spec.label, "category": spec.category, "trust": trust,
                        "description": spec.description[:300], "inputs": plan,
                        "outputs": [{"id": p.id, "label": p.label, "type": p.type, "data_type": p.data_type} for p in spec.outputs]})
    out += _connectors_for(obj)
    rank = {t: k for k, t in enumerate(TRUST_ORDER)}
    # connectors first (they bring data in) in their own order, then blocks and tools, best trusted first
    order = list(CONNECTORS)
    return sorted(out, key=lambda a: (0, order.index(a["node"]), "") if a.get("kind") == "connector"
                  else (1, rank.get(a["trust"], len(rank)), a["label"].lower()))


def _connectors_for(obj: dict) -> list[dict]:
    from services.flow.core import REGISTRY
    out = []
    for node_id, c in CONNECTORS.items():
        spec = REGISTRY.get(node_id)
        props = obj["properties"]
        if not spec or any(props.get(name, {}).get("value") in (None, "") for name in c["required"]):
            continue
        fills = {param: prop for param, prop in c["fills"].items() if props.get(prop, {}).get("value") not in (None, "")}
        out.append({"node": spec.id, "label": spec.label, "category": spec.category, "trust": "connector", "kind": "connector",
                    "description": spec.description[:300], "inputs": {}, "fills": fills,
                    "outputs": [{"id": p.id, "label": p.label, "type": p.type, "data_type": p.data_type} for p in spec.outputs]})
    return out


def graph_for(obj: dict, action: dict, params: dict | None = None) -> dict:
    """The Canvas graph that runs ``action`` on ``obj`` with ``params`` (its settings; defaults otherwise). A connector
    takes its settings from the object's properties first, then from ``params``."""
    nodes, edges = [], []
    fills = {param: obj["properties"][prop]["value"] for param, prop in (action.get("fills") or {}).items()}
    params = {**fills, **(params or {})}
    for k, (port, how) in enumerate(action["inputs"].items()):
        prop = obj["properties"][how["property"]]
        src = f"in{k}"
        if (T.supplies(prop.get("type")) or ("files",))[0] == "table":
            nodes.append({"id": src, "type": "dataset_source", "position": {"x": 0, "y": k * 170},
                          "data": {"label": how["property"], "params": {"dataset": prop["value"]}}})
        else:
            nodes.append({"id": src, "type": "file_source", "position": {"x": 0, "y": k * 170},
                          "data": {"label": how["property"], "params": {"folder": prop["value"], "pattern": "*",
                                                                        "data_type": prop.get("type")}}})
        out_port = "out"
        if how.get("converter"):
            conv = f"conv{k}"
            nodes.append({"id": conv, "type": how["converter"], "position": {"x": 300, "y": k * 170},
                          "data": {"label": how["converter_label"], "params": {}}})
            edges.append({"source": src, "sourceHandle": "out", "target": conv, "targetHandle": how["in_port"]})
            src, out_port = conv, how["out_port"]
        edges.append({"source": src, "sourceHandle": out_port, "target": "action", "targetHandle": port})
    nodes.append({"id": "action", "type": action["node"], "position": {"x": 620, "y": 0},
                  "data": {"label": action["label"], "params": dict(params or {})}})
    return {"nodes": nodes, "edges": edges}


def _prop_name(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w .:()/·-]", "", text)).strip()[:80] or "result"


def _write_back(store: ObjectStore, obj: dict, action: dict, run, rid: str) -> list[str]:
    """The action's outputs as properties of the object, each naming the run that made it."""
    from services.flow import engine
    st = run.states.get("action")
    written = []
    prov = (provenance("connector", run_id=run.id, source=action["node"]) if action.get("kind") == "connector" else
            provenance("block_run", run_id=run.id, source=action["node"],
                       block_id=action["node"].split(":", 1)[1] if ":" in action["node"] else None))
    for port in action["outputs"]:
        try:
            art = engine.load_output(st.key, port["id"])
        except KeyError:
            continue
        name = _prop_name(f"{action['label']} · {port['label']}")
        if art.kind == "files" and art.path:
            dest = FILES / obj["id"] / rid / port["id"]
            shutil.copytree(art.path, dest, dirs_exist_ok=True)
            store.set_property(obj["id"], name, str(dest), prov, port.get("data_type"))
        elif art.kind == "table" and art.path:
            store.set_property(obj["id"], name, _save_table(art.path, f"{obj['label']} · {action['label']} · {port['label']}",
                                                            obj, action, run.id), prov, "Dataset")
        elif art.kind in ("text", "json", "model"):
            store.set_property(obj["id"], name, art.value, prov, None)
        else:
            continue
        written.append(name)
    return written


def _save_table(parquet: str, name: str, obj: dict, action: dict, run_id: str) -> str:
    from services.common.are_types import DatasetSource
    from services.data import ingest
    from services.data.api import get_catalog
    from services.data.catalog import new_id
    cat = get_catalog()
    ds_id = new_id()
    cat.dir_for(ds_id).mkdir(parents=True, exist_ok=True)
    shutil.copy2(parquet, cat.parquet_path(ds_id))
    ingest.finalize(cat, ds_id, name=name[:120], kind="derived", fmt="derived",
                    description=f"Made by {action['label']} on the object {obj['label']} (run {run_id})",
                    source=DatasetSource(kind="derived", query_spec={"object": obj["id"], "run": run_id, "node": action["node"]}))
    return ds_id


def run_action(oid: str, node: str, store: ObjectStore | None = None, wait: bool = False, params: dict | None = None) -> str:
    """Start ``node`` on the object; returns the action-run id (the store records its status and what it wrote)."""
    from services.flow import engine
    store = store or get_store()
    obj = store.get(oid)
    if not obj:
        raise ObjectError("no such object")
    action = next((a for a in actions_for(obj) if a["node"] == node), None)
    if not action:
        raise ObjectError("this object's properties cannot run that block or tool")
    rid = store.start_run(oid, node, action["label"])
    run = engine.register(graph_for(obj, action, params), source="object")
    store.update_run(rid, run_id=run.id)

    def work() -> None:
        with _lock:
            _active.add(rid)
        try:
            engine.execute(run)
            st = run.states.get("action")
            if run.status != "done" or not st or st.status not in ("done", "cached"):
                failed = next((s for s in run.states.values() if s.status == "error"), None)
                store.update_run(rid, status="failed", finished=now(),
                                 error=(failed.error if failed else f"the run ended {run.status}")[:1000])
                return
            store.update_run(rid, status="done", finished=now(), written=_write_back(store, obj, action, run, rid))
        except Exception as e:                  # recorded on the run; never takes the API down
            log.exception("object action %s failed", rid)
            store.update_run(rid, status="failed", finished=now(), error=f"{type(e).__name__}: {e}"[:1000])
        finally:
            with _lock:
                _active.discard(rid)

    if wait:
        work()
    else:
        threading.Thread(target=work, daemon=True, name=f"object-action-{rid}").start()
    return rid


def runs(oid: str, store: ObjectStore | None = None) -> list[dict]:
    """The object's action runs; one still marked running that no thread is working on was interrupted by a restart."""
    store = store or get_store()
    out = store.runs(oid)
    with _lock:
        active = set(_active)
    for r in out:
        if r["status"] == "running" and r["id"] not in active:
            r["status"], r["error"] = "failed", r.get("error") or "interrupted: the backend restarted"
    return out
