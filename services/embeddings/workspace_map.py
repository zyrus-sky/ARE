"""The workspace map (implementation_plan.md §20): the user's datasets, papers, pipelines and the references of installed
plugins' knowledge banks (§21.9) laid out by similarity.

The similarity layout of the v2 architecture (§4A) as a lens on the workspace, not the main surface. Each item is
described in text (a dataset by its name, description, tags and columns; a paper by its title, abstract and Method
Card task; a pipeline by its name, nodes and the datasets it reads), embedded with the local sentence-transformers
model (`embed.generate_embedding`), cached in LanceDB, and projected to 2-D with UMAP (`project.CanvasProjector`).
Edges join items above a similarity threshold the user sets and show the words the two share. The toggle of §4A.1
applies: embedding can be switched off globally, and any item can be left out so it is never embedded.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import threading
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from services.embeddings.embed import backend_name, generate_embedding
from services.embeddings.project import _STOPWORDS, CanvasProjector, _cosine_similarity
from services.embeddings.toggle import SimilarityToggleManager

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
ROOT = _PROJECT_ROOT / "data" / "map"
DB_PATH = _PROJECT_ROOT / "data" / "lancedb"
NAMESPACE = "workspace_map"
DEFAULT_THRESHOLD = 0.5
MAX_NEIGHBOURS = 5
MAX_TEXT = 2000
MAX_TERMS = 4
# Words every description has (the templates below, and the boilerplate of abstracts): never shown as the reason
# two items are alike.
_STOP = _STOPWORDS | {
    "tags", "steps", "task", "nodes", "pipeline", "untitled", "this", "that", "these", "which", "their", "its", "has",
    "have", "can", "not", "but", "also", "than", "into", "such", "while", "our", "we", "use", "used", "using", "based",
    "new", "show", "shows", "study", "paper", "propose", "proposed", "approach", "method", "methods", "results",
    "research", "demonstrating", "demonstrate", "comprehensive", "designed", "involving", "including", "across", "over",
    "between", "both", "each", "more", "most", "well", "high", "different", "various", "however", "work", "present",
}


def _words(text: str) -> Counter:
    return Counter(w for w in re.findall(r"[a-z][a-z0-9]{2,}", text.lower()) if w not in _STOP)


def shared_terms(a: Counter, b: Counter, doc_freq: dict[str, int], titles: set[str]) -> list[str]:
    """The words two items share that best explain the edge: words in either title first, then words both use often,
    then words rare in the workspace (a word every item has explains nothing)."""
    def rank(w: str):
        return (-(min(a[w], b[w]) + (2 if w in titles else 0)), doc_freq.get(w, 0), -len(w), w)
    return sorted(a.keys() & b.keys(), key=rank)[:MAX_TERMS]


@dataclass
class Item:
    id: str              # "<kind>:<ref>"
    kind: str            # dataset | paper | pipeline | reference
    ref: str             # the dataset, intake job or pipeline id
    label: str
    sublabel: str
    text: str

    @property
    def hash(self) -> str:
        return hashlib.sha1(self.text.encode("utf-8")).hexdigest()[:16]


def _dataset_item(d) -> Item:
    prof = {p.name: p for p in d.profile or []}
    cols = []
    for c in d.columns[:40]:
        p = prof.get(c.name)
        extra = ""
        if p and p.top and str(c.type).upper().startswith(("VARCHAR", "TEXT")):
            extra = " e.g. " + ", ".join(str(v) for v, _ in p.top[:3])
        cols.append(f"{c.name}{extra}")
    text = (f"{d.name}. {d.description or ''} Tags: {', '.join(d.tags)}. "
            f"Columns: {'; '.join(cols)}.")
    return Item(f"dataset:{d.id}", "dataset", d.id, d.name, f"{d.row_count:,} rows · {len(d.columns)} columns", text[:MAX_TEXT])


def _paper_item(job) -> Item | None:
    paper = job.readiness.paper if job.readiness else None
    if not paper or not paper.title:
        return None
    card = job.method_card
    task = (card.task.value or card.task.unverified_value) if card and card.task else None
    authors = paper.authors[0].split()[-1] + (" et al." if len(paper.authors) > 1 else "") if paper.authors else ""
    text = f"{paper.title}. {paper.abstract or ''} {('Task: ' + task) if task else ''}"
    return Item(f"paper:{job.id}", "paper", job.id, paper.title, " · ".join(x for x in (authors, str(paper.year or "")) if x),
                text[:MAX_TEXT])


def _pipeline_item(path: Path, dataset_names: dict[str, str]) -> Item | None:
    try:
        p = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    nodes = (p.get("graph") or {}).get("nodes") or []
    labels = [str((n.get("data") or {}).get("label") or n.get("type")) for n in nodes]
    used = [dataset_names.get(((n.get("data") or {}).get("params") or {}).get("dataset"), "")
            for n in nodes if n.get("type") == "dataset_source"]
    text = (f"{p.get('name') or 'pipeline'}. {p.get('description') or ''} Steps: {'; '.join(labels)}. "
            f"Data: {', '.join(u for u in used if u)}.")
    return Item(f"pipeline:{p.get('id') or path.stem}", "pipeline", p.get("id") or path.stem, p.get("name") or "Pipeline",
                f"{len(nodes)} nodes", text[:MAX_TEXT])


def _reference_item(r) -> Item:
    """A knowledge-bank reference (services/orchestrator/knowledge.py)."""
    text = f"{r.title}. {r.description} Tags: {', '.join(r.tags)}. A {r.type.replace('_', ' ')} from {r.plugin_name}."
    return Item(f"reference:{r.id}", "reference", r.id, r.title, f"{r.type.replace('_', ' ')} · {r.plugin_name}", text[:MAX_TEXT])


def collect_items(datasets: list, intake_jobs: list, pipelines_dir: Path | None, references: list = ()) -> list[Item]:
    """Every dataset, Library paper (once per title: the newest intake), saved pipeline and knowledge-bank reference."""
    items = [_dataset_item(d) for d in datasets]
    seen: set[str] = set()
    for job in intake_jobs:                       # newest first
        it = _paper_item(job)
        if it and it.label.lower() not in seen:
            seen.add(it.label.lower())
            items.append(it)
    names = {d.id: d.name for d in datasets}
    if pipelines_dir and pipelines_dir.is_dir():
        for f in sorted(pipelines_dir.glob("*.json")):
            if it := _pipeline_item(f, names):
                items.append(it)
    items += [_reference_item(r) for r in references]
    return items


class WorkspaceMap:
    def __init__(self, root: Path = ROOT, store=None, embed: Callable[[str], tuple[list[float], str]] = generate_embedding,
                 backend: Callable[[], str] = backend_name, sources: Callable[[], list[Item]] | None = None,
                 projector: Callable[..., Any] = CanvasProjector):
        self.root = root
        self._store = store
        self._embed = embed
        self._backend = backend
        self._sources = sources
        self._projector = projector
        self._toggle = SimilarityToggleManager(config_path=root / "config.json")
        self._lock = threading.Lock()
        self._coords: dict[str, Any] = {}          # item set signature → coordinates (UMAP is slow; redo only on change)

    @property
    def store(self):
        if self._store is None:
            from services.embeddings.store import VectorStore
            self._store = VectorStore(DB_PATH)
        return self._store

    def items(self) -> list[Item]:
        if self._sources:
            return self._sources()
        from services.data.api import get_catalog
        from services.flow.api import PIPELINES
        from services.intake.jobs import get_store
        from services.orchestrator.knowledge import references
        return collect_items(get_catalog().list(), get_store().list(200), PIPELINES, references())

    # ─── the §4A.1 toggle ───
    def _skipped_path(self) -> Path:
        return self.root / "skipped.json"

    def skipped(self) -> set[str]:
        try:
            return set(json.loads(self._skipped_path().read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return set()

    def set_skipped(self, item_id: str, skip: bool) -> None:
        with self._lock:
            s = self.skipped()
            (s.add if skip else s.discard)(item_id)
            self.root.mkdir(parents=True, exist_ok=True)
            self._skipped_path().write_text(json.dumps(sorted(s)), encoding="utf-8")
            if skip:
                self.store.delete(item_id)         # a left-out item keeps no vector

    @property
    def enabled(self) -> bool:
        return self._toggle.auto_embed_enabled

    def set_enabled(self, enabled: bool) -> None:
        self._toggle.set_global_toggle(enabled)

    # ─── the map ───
    def _vectors(self, items: list[Item]) -> dict[str, list[float]]:
        """Embeds the items whose text changed since they were last embedded; the rest come from the store."""
        cached = {r["id"]: r for r in self.store.get_all(NAMESPACE)}
        out: dict[str, list[float]] = {}
        for it in items:
            rec = cached.get(it.id)
            if rec and (rec.get("metadata") or {}).get("hash") == it.hash:
                out[it.id] = [float(x) for x in rec["vector"]]
                continue
            vec, _ = self._embed(it.text)
            self.store.add_node_vector(it.id, vec, it.label, it.text, namespace=NAMESPACE,
                                       metadata={"hash": it.hash, "kind": it.kind})
            out[it.id] = vec
        return out

    def build(self, threshold: float = DEFAULT_THRESHOLD) -> dict[str, Any]:
        threshold = min(max(float(threshold), 0.0), 1.0)
        items = self.items()
        skipped = self.skipped()
        base = {"enabled": self.enabled, "threshold": threshold, "backend": self._backend(), "edges": [], "neighbours": {}}
        if not self.enabled:                       # nothing is embedded: items in a plain grid
            cols = max(1, math.ceil(math.sqrt(len(items))))
            return {**base, "items": [{**self._public(it, it.id in skipped), "x": (k % cols) * 260.0, "y": (k // cols) * 120.0}
                                      for k, it in enumerate(items)]}
        with self._lock:
            active = [it for it in items if it.id not in skipped]
            vectors = self._vectors(active)
        nodes = [{"id": it.id, "vector": vectors[it.id], "label": it.label, "text_summary": it.text} for it in active]
        nodes += [{"id": it.id, "label": it.label, "text_summary": "", "skipped": True} for it in items if it.id in skipped]
        signature = hashlib.sha1("|".join(sorted(f"{it.id}:{it.hash}" for it in active)).encode()).hexdigest()
        projector = self._projector(similarity_threshold=threshold)
        if signature not in self._coords:
            self._coords = {signature: projector.project_nodes(nodes)["coordinates"]}
        coords = self._coords[signature]
        words = {it.id: _words(it.label + " " + it.text) for it in active}
        doc_freq: dict[str, int] = {}
        for ws in words.values():
            for w in ws:
                doc_freq[w] = doc_freq.get(w, 0) + 1
        edges, neighbours = [], {it.id: [] for it in active}
        for a in range(len(active)):
            for b in range(a + 1, len(active)):
                x, y = active[a], active[b]
                sim = round(_cosine_similarity(vectors[x.id], vectors[y.id]), 4)
                if sim >= threshold:
                    titles = set(_words(x.label)) | set(_words(y.label))
                    edges.append({"from": x.id, "to": y.id, "similarity": sim,
                                  "terms": shared_terms(words[x.id], words[y.id], doc_freq, titles)})
                neighbours[x.id].append({"id": y.id, "similarity": sim})
                neighbours[y.id].append({"id": x.id, "similarity": sim})
        for k in neighbours:
            neighbours[k] = sorted(neighbours[k], key=lambda n: -n["similarity"])[:MAX_NEIGHBOURS]
        out_items = []
        for k, it in enumerate(items):
            c = coords.get(it.id) or {"x": -600.0, "y": 300.0 + k * 40}
            out_items.append({**self._public(it, it.id in skipped), "x": c["x"], "y": c["y"]})
        return {**base, "items": out_items, "edges": edges, "neighbours": neighbours}

    @staticmethod
    def _public(it: Item, skipped: bool) -> dict[str, Any]:
        return {"id": it.id, "kind": it.kind, "ref": it.ref, "label": it.label, "sublabel": it.sublabel, "skipped": skipped}


_map: WorkspaceMap | None = None


def get_map() -> WorkspaceMap:
    global _map
    if _map is None:
        _map = WorkspaceMap()
    return _map
