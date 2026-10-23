"""Run a canvas graph: dependency order, per-node caching, cancellation, status for the UI.

Graph format (React Flow): {"nodes": [{"id", "type", "data": {"params": {...}}}], "edges": [{"source", "sourceHandle",
"target", "targetHandle"}]}. Each node's outputs are cached under a key built from its type, parameters and the keys
of its inputs, so re-running after changing one node only recomputes that node and what depends on it.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import threading
import time
import traceback
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from services.flow import nodes_analysis, nodes_blocks, nodes_eo, nodes_more, nodes_sim, nodes_table, nodes_tools  # noqa: F401 — register nodes
from services.flow.core import REGISTRY, Artifact, Cancelled, Ctx, NodeError

ENGINE_VERSION = "1"
_PROJECT_ROOT = Path(__file__).resolve().parents[2]
ROOT = Path(os.environ.get("ARE_FLOW_DIR", _PROJECT_ROOT / "data" / "flow"))
CACHE_LIMIT_BYTES = int(float(os.environ.get("ARE_FLOW_CACHE_GB", "5")) * 1024 ** 3)
NO_CACHE = {"save_dataset", "export_file"}          # side effects: always run


class GraphError(ValueError):
    pass


@dataclass
class NodeState:
    status: str = "pending"            # pending | running | done | cached | error | skipped | cancelled
    key: str | None = None
    duration_ms: float | None = None
    error: str | None = None
    logs: list[str] = field(default_factory=list)
    queries: list[str] = field(default_factory=list)
    outputs: dict[str, dict] = field(default_factory=dict)


@dataclass
class Run:
    id: str
    graph: dict
    target: str | None
    status: str = "running"            # running | done | error | cancelled
    states: dict[str, NodeState] = field(default_factory=dict)
    started: float = field(default_factory=time.time)
    finished: float | None = None
    cancel: threading.Event = field(default_factory=threading.Event)
    source: str = "canvas"             # canvas | ask | schema

    def to_dict(self) -> dict:
        return {"id": self.id, "status": self.status, "target": self.target, "started": self.started,
                "finished": self.finished, "source": self.source,
                "states": {k: asdict(v) for k, v in self.states.items()}}


def parse(graph: dict) -> tuple[dict[str, dict], list[dict]]:
    nodes = {n["id"]: n for n in graph.get("nodes") or [] if n.get("type") in REGISTRY}
    unknown = [n.get("type") for n in graph.get("nodes") or [] if n.get("type") not in REGISTRY]
    if unknown:
        raise GraphError(f"unknown node type(s): {', '.join(map(str, sorted(set(unknown))))}")
    edges = [e for e in graph.get("edges") or [] if e.get("source") in nodes and e.get("target") in nodes]
    for e in edges:
        src, dst = REGISTRY[nodes[e["source"]]["type"]], REGISTRY[nodes[e["target"]]["type"]]
        sh = e.get("sourceHandle") or src.outputs[0].id if src.outputs else None
        th = e.get("targetHandle") or (dst.inputs[0].id if dst.inputs else None)
        if sh not in {p.id for p in src.outputs} or th not in {p.id for p in dst.inputs}:
            raise GraphError(f"connection {e['source']}→{e['target']} uses an unknown port")
        e["sourceHandle"], e["targetHandle"] = sh, th
    return nodes, edges


def order(nodes: dict[str, dict], edges: list[dict], target: str | None = None) -> list[str]:
    deps = {n: {e["source"] for e in edges if e["target"] == n} for n in nodes}
    if target:
        if target not in nodes:
            raise GraphError("target node not in graph")
        keep, stack = set(), [target]
        while stack:
            n = stack.pop()
            if n not in keep:
                keep.add(n)
                stack.extend(deps[n])
        deps = {n: d for n, d in deps.items() if n in keep}
    done, out = set(), []
    while len(out) < len(deps):
        ready = sorted(n for n, d in deps.items() if n not in done and d <= done)
        if not ready:
            raise GraphError("the pipeline has a cycle")
        for n in ready:
            done.add(n)
            out.append(n)
    return out


def _params(node: dict) -> dict:
    """The node's parameters, with every declared default filled in for keys the graph leaves out."""
    data = node.get("data") or {}
    given = {k: v for k, v in (data.get("params") or {}).items() if v is not None}
    return {**{p.key: p.default for p in REGISTRY[node["type"]].params}, **given}


def cache_key(node: dict, input_keys: dict[str, str]) -> str:
    params = _params(node)
    spec = REGISTRY[node["type"]]
    extra: dict[str, Any] = {"version": spec.version} if spec.version else {}
    if spec.fingerprint:
        extra["fingerprint"] = spec.fingerprint(params)
    if node["type"] == "dataset_source" and params.get("dataset"):
        from services.data.api import get_catalog
        info = get_catalog().get(params["dataset"])
        extra["dataset_version"] = info.updated_at if info else None
    blob = json.dumps([ENGINE_VERSION, node["type"], params, sorted(input_keys.items()), extra], sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()[:24]


def _cache_dir(key: str) -> Path:
    return ROOT / "cache" / key


def _load_cached(key: str) -> tuple[dict[str, Artifact], dict] | None:
    manifest = _cache_dir(key) / "manifest.json"
    if not manifest.is_file():
        return None
    m = json.loads(manifest.read_text(encoding="utf-8"))
    arts = {k: Artifact.from_json(v) for k, v in m["outputs"].items()}
    if any(a.path and not Path(a.path).exists() for a in arts.values()):
        return None
    os.utime(manifest)
    return arts, m


def execute(run: Run, use_cache: bool = True) -> Run:
    """Run synchronously, updating ``run.states`` as nodes finish."""
    try:
        nodes, edges = parse(run.graph)
        seq = order(nodes, edges, run.target)
    except GraphError as e:
        run.status, run.finished = "error", time.time()
        run.states["__graph__"] = NodeState(status="error", error=str(e))
        return run
    run.states.update({n: NodeState() for n in seq})
    produced: dict[str, dict[str, Artifact]] = {}
    keys: dict[str, str] = {}
    failed = False
    for nid in seq:
        st = run.states[nid]
        node = nodes[nid]
        spec = REGISTRY[node["type"]]
        if run.cancel.is_set():
            st.status = "cancelled"
            continue
        incoming = [e for e in edges if e["target"] == nid]
        if failed and any(run.states[e["source"]].status in ("error", "skipped", "cancelled") for e in incoming):
            st.status, st.error = "skipped", "an upstream node failed"
            continue
        inputs = {e["targetHandle"]: produced[e["source"]][e["sourceHandle"]] for e in incoming
                  if e["source"] in produced and e["sourceHandle"] in produced[e["source"]]}
        missing = [p.label for p in spec.inputs if not p.optional and p.id not in inputs]
        if missing:
            st.status, st.error = "error", f"connect: {', '.join(missing)}"
            failed = True
            continue
        key = cache_key(node, {e["targetHandle"]: keys[e["source"]] + ":" + e["sourceHandle"] for e in incoming if e["source"] in keys})
        keys[nid] = st.key = key
        t0 = time.perf_counter()
        cached = _load_cached(key) if use_cache and node["type"] not in NO_CACHE else None
        if cached:
            produced[nid], m = cached
            st.status, st.logs, st.queries = "cached", m.get("logs", []), m.get("queries", [])
            st.duration_ms = round((time.perf_counter() - t0) * 1000, 1)
            st.outputs = {k: a.summary() for k, a in produced[nid].items()}
            continue
        st.status = "running"
        out_dir = _cache_dir(key)
        shutil.rmtree(out_dir, ignore_errors=True)
        ctx = Ctx(out_dir, nid, run.cancel)
        t0 = time.perf_counter()
        try:
            outs = spec.run(ctx, inputs, _params(node))
            missing_out = [p.id for p in spec.outputs if p.id not in outs]
            if missing_out:
                raise NodeError(f"internal: no output for {missing_out}")
            produced[nid] = outs
            (out_dir / "manifest.json").write_text(json.dumps({
                "outputs": {k: a.to_json() for k, a in outs.items()}, "logs": ctx.logs, "queries": ctx.queries,
                "type": node["type"], "created": time.time()}, default=str), encoding="utf-8")
            st.status = "done"
            st.outputs = {k: a.summary() for k, a in outs.items()}
        except Cancelled:
            st.status = "cancelled"
        except NodeError as e:
            st.status, st.error = "error", str(e)
            failed = True
        except Exception as e:  # a bug or library error inside a node: report it on the node, keep the API up
            st.status, st.error = "error", f"{type(e).__name__}: {str(e).splitlines()[0][:400] if str(e) else ''}"
            st.logs.append(traceback.format_exc(limit=3))
            failed = True
        finally:
            st.duration_ms = round((time.perf_counter() - t0) * 1000, 1)
            st.logs = st.logs + ctx.logs
            st.queries = ctx.queries
    run.status = "cancelled" if run.cancel.is_set() else ("error" if failed else "done")
    run.finished = time.time()
    prune_cache()
    return run


def load_output(key: str, port: str) -> Artifact:
    cached = _load_cached(key)
    if not cached or port not in cached[0]:
        raise KeyError(f"no output {port!r} for {key}")
    return cached[0][port]


def prune_cache(limit: int = CACHE_LIMIT_BYTES) -> None:
    root = ROOT / "cache"
    if not root.is_dir():
        return
    entries = []
    for d in root.iterdir():
        m = d / "manifest.json"
        if d.is_dir():
            size = sum(f.stat().st_size for f in d.rglob("*") if f.is_file())
            entries.append((m.stat().st_mtime if m.exists() else 0.0, size, d))
    total = sum(e[1] for e in entries)
    for _, size, d in sorted(entries):
        if total <= limit:
            break
        shutil.rmtree(d, ignore_errors=True)
        total -= size


# ─── background runs ──────────────────────────────────────────────────────────

_runs: dict[str, Run] = {}
_lock = threading.Lock()
MAX_RUNS = 50


def register(graph: dict, target: str | None = None, source: str = "canvas") -> Run:
    """A new run, visible to ``get_run`` and ``recent_runs``; the caller executes it."""
    run = Run(id=uuid.uuid4().hex[:12], graph=graph, target=target, source=source)
    with _lock:
        if len(_runs) >= MAX_RUNS:
            for old in sorted(_runs.values(), key=lambda r: r.started)[: len(_runs) - MAX_RUNS + 1]:
                if old.status != "running":
                    _runs.pop(old.id, None)
        _runs[run.id] = run
    return run


def start(graph: dict, target: str | None = None, use_cache: bool = True) -> Run:
    run = register(graph, target)
    threading.Thread(target=execute, args=(run, use_cache), daemon=True, name=f"flow-{run.id}").start()
    return run


def get_run(run_id: str) -> Run | None:
    return _runs.get(run_id)


def recent_runs() -> list[Run]:
    """Runs since the backend started (at most ``MAX_RUNS``), newest first."""
    with _lock:
        return sorted(_runs.values(), key=lambda r: r.started, reverse=True)
