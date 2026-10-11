"""Knowledge banks of installed plugins (implementation_plan.md §21.9): the references a plugin brings, listed in the
Library, placed on the workspace map and found from the command palette.

A plugin declares its bank in plugin.json (``knowledge_bank.index``: a CSV with id, title, type, url_or_path, tags,
description; ``local_refs_dir``: where its local files are). A reference is either a web address or a file inside the
plugin, which is served only from within that plugin's folder.
"""

from __future__ import annotations

import csv
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
PLUGINS_DIR = _PROJECT_ROOT / "plugins"
MAX_REFS = 2000

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])


@dataclass
class Reference:
    id: str                    # "<plugin>:<id in the bank>"
    plugin: str
    plugin_name: str
    title: str
    type: str                  # paper | dataset | dataset_spec | methodology | … as the bank says
    url: str | None            # a web address
    path: str | None           # a file in the plugin (relative to the bank's index)
    available: bool            # the web address, or the local file exists
    tags: list[str] = field(default_factory=list)
    description: str = ""

    def public(self) -> dict:
        return asdict(self)


def _bank(plugin_dir: Path) -> tuple[dict, Path] | None:
    try:
        manifest = json.loads((plugin_dir / "plugin.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    index = (manifest.get("knowledge_bank") or {}).get("index")
    if not index:
        return None
    path = (plugin_dir / index).resolve()
    if plugin_dir.resolve() not in path.parents or not path.is_file():
        return None
    return manifest, path


def _scan(plugins_dir: Path) -> list[tuple[Reference, Path | None]]:
    """Every reference of every installed plugin's knowledge bank, with its local file (inside the plugin) if any."""
    out: list[tuple[Reference, Path | None]] = []
    if not plugins_dir.is_dir():
        return out
    for d in sorted(p for p in plugins_dir.iterdir() if p.is_dir()):
        found = _bank(d)
        if not found:
            continue
        manifest, index = found
        plugin, name = str(manifest.get("id") or d.name), str(manifest.get("name") or d.name)
        try:
            rows = list(csv.DictReader(index.read_text(encoding="utf-8-sig").splitlines()))
        except (OSError, csv.Error):
            continue
        for row in rows[:MAX_REFS]:
            ref_id, title = (row.get("id") or "").strip(), (row.get("title") or "").strip()
            if not ref_id or not title:
                continue
            where = (row.get("url_or_path") or "").strip()
            web = where.startswith(("http://", "https://"))
            local = None if web or not where else (index.parent / where).resolve()
            if local is not None and d.resolve() not in local.parents:
                local = None                                  # never a file outside the plugin
            out.append((Reference(
                id=f"{plugin}:{ref_id}", plugin=plugin, plugin_name=name, title=title, type=(row.get("type") or "reference").strip(),
                url=where if web else None, path=where if local is not None else None,
                available=web or (local is not None and local.is_file()),
                tags=[t.strip() for t in (row.get("tags") or "").replace(",", ";").split(";") if t.strip()],
                description=(row.get("description") or "").strip()), local))
    return out


def references(plugins_dir: Path | None = None) -> list[Reference]:
    return [r for r, _ in _scan(plugins_dir or PLUGINS_DIR)]


def reference_file(ref_id: str, plugins_dir: Path | None = None) -> Path | None:
    """The local file of a reference, only from inside its plugin's folder."""
    return next((f for r, f in _scan(plugins_dir or PLUGINS_DIR) if r.id == ref_id and f is not None and f.is_file()), None)


@router.get("")
def list_references(q: str = "", plugin: str | None = None) -> list[dict]:
    words = q.lower().split()
    out = []
    for r in references():
        if plugin and r.plugin != plugin:
            continue
        hay = " ".join([r.title, r.description, r.type, r.plugin_name, *r.tags]).lower()
        if all(w in hay for w in words):
            out.append(r.public())
    return out


@router.get("/{ref_id}/file")
def open_reference(ref_id: str):
    f = reference_file(ref_id)
    if not f:
        raise HTTPException(404, "this reference has no local file here")
    return FileResponse(f, filename=f.name)
