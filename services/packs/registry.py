"""Loading domain packs from disk, and the state ARE keeps about them (built runtimes, tool test results).

First-party packs ship in the repository under ``packs/``. A pack folder holds ``pack.json``, ``runtimes/<id>/
runtime.json``, ``tools/<id>/tool.json`` (+ code + ``tests/``), ``templates/*.json``, an optional playbook and
knowledge files. State lives in ``data/packs/state.json``.

Tailored tools (services/packs/tailor.py) are user-approved copies of a pack's tools, kept under
``data/packs/variants/<pack>/tools/<id>/`` and loaded into their pack: they use its runtimes and helper library.
Third-party packs (services/packs/install.py) are installed under ``data/packs/installed/<id>/``; their playbooks
reach Ask only after the user turns that on.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from services.packs.model import PackSpec, RuntimeSpec, TemplateSpec, ToolSpec

log = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
PACKS_DIR = _PROJECT_ROOT / "packs"
DATA_DIR = _PROJECT_ROOT / "data" / "packs"


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# The pack's shared helpers a tool gets, by the tool's language (are_io.py for Python tools, are_io.R for R tools)
LIB_SUFFIXES = {"python": (".py",), "r": (".r",)}


def dir_hash(folder: Path, skip: tuple[str, ...] = ("tests",), suffixes: tuple[str, ...] | None = None) -> str:
    """Content hash of a tool or runtime folder (names and bytes), for cache keys and versions; ``suffixes`` limits it
    to files with those (lower-case) extensions."""
    h = hashlib.sha256()
    for p in sorted(folder.rglob("*")):
        rel = p.relative_to(folder)
        if p.is_file() and not (rel.parts and rel.parts[0] in skip) and "__pycache__" not in rel.parts \
                and (suffixes is None or p.suffix.lower() in suffixes):
            h.update(str(rel).replace("\\", "/").encode())
            h.update(p.read_bytes())
    return h.hexdigest()


@dataclass
class Tool:
    pack: str
    spec: ToolSpec
    folder: Path
    hash: str
    lib: Path | None = None                   # the pack's shared helpers, staged next to the tool's code
    origin: dict | None = None                # tailored tools: tailor.json (parent, request, job)

    @property
    def key(self) -> str:
        return f"{self.pack}.{self.spec.id}"


@dataclass
class Runtime:
    pack: str
    spec: RuntimeSpec
    folder: Path
    hash: str

    @property
    def key(self) -> str:
        return f"{self.pack}-{self.spec.id}"


@dataclass
class Pack:
    spec: PackSpec
    folder: Path
    runtimes: dict[str, Runtime] = field(default_factory=dict)
    tools: dict[str, Tool] = field(default_factory=dict)
    templates: dict[str, TemplateSpec] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    third_party: bool = False
    source: dict | None = None                # third-party packs: where it was installed from

    def playbook(self) -> str:
        if self.spec.playbook and (self.folder / self.spec.playbook).is_file():
            return (self.folder / self.spec.playbook).read_text(encoding="utf-8")
        return ""


def make_tool(pack: str, spec: ToolSpec, folder: Path, lib: Path, origin: dict | None = None) -> Tool:
    lib_ = lib if lib.is_dir() else None
    h = dir_hash(folder) + (dir_hash(lib_, suffixes=LIB_SUFFIXES[spec.language]) if lib_ else "")
    return Tool(pack, spec, folder, hashlib.sha256(h.encode()).hexdigest(), lib_, origin)


def _origin(folder: Path) -> dict:
    """Where an approved tool came from: tailor.json (a changed copy of a tool) or method.json (a paper's method)."""
    for name in ("tailor.json", "method.json"):
        if (folder / name).is_file():
            return json.loads((folder / name).read_text(encoding="utf-8"))
    return {}


def _runtime_ok(pack: Pack, rid: str) -> bool:
    """A tool's runtime: one of its pack's, "core", or another pack's as "<pack>/<runtime>" (checked when used)."""
    return rid in pack.runtimes or rid == "core" or "/" in rid


def _add_variants(pack: Pack, folder: Path) -> None:
    """Tools the user approved for this pack: tailored copies and methods implemented from papers."""
    for f in sorted(folder.glob("tools/*/tool.json")):
        try:
            spec = ToolSpec.model_validate_json(f.read_text(encoding="utf-8"))
            origin = _origin(f.parent)
        except (OSError, ValidationError, ValueError) as e:
            pack.errors.append(f"tailored tool {f.parent.name}: {str(e)[:300]}")
            continue
        if spec.id in pack.tools:
            pack.errors.append(f"tailored tool {spec.id}: a tool with this id already exists")
        elif not _runtime_ok(pack, spec.runtime):
            pack.errors.append(f"tailored tool {spec.id}: unknown runtime {spec.runtime}")
        else:
            pack.tools[spec.id] = make_tool(pack.spec.id, spec, f.parent, pack.folder / "lib", origin)


def _load(folder: Path) -> Pack | None:
    try:
        spec = PackSpec.model_validate_json((folder / "pack.json").read_text(encoding="utf-8"))
    except (OSError, ValidationError, ValueError) as e:
        log.warning("pack %s: invalid pack.json: %s", folder.name, e)
        return None
    pack = Pack(spec, folder)
    for kind, pattern, model in (("runtime", "runtimes/*/runtime.json", RuntimeSpec), ("tool", "tools/*/tool.json", ToolSpec)):
        for f in sorted(folder.glob(pattern)):
            try:
                item = model.model_validate_json(f.read_text(encoding="utf-8"))
            except (ValidationError, ValueError) as e:
                pack.errors.append(f"{kind} {f.parent.name}: {str(e)[:300]}")
                continue
            if kind == "runtime":
                pack.runtimes[item.id] = Runtime(spec.id, item, f.parent, hashlib.sha256(f.read_bytes()).hexdigest())
            else:
                pack.tools[item.id] = make_tool(spec.id, item, f.parent, folder / "lib")
    for t in pack.tools.values():
        if not _runtime_ok(pack, t.spec.runtime):
            pack.errors.append(f"tool {t.spec.id}: unknown runtime {t.spec.runtime}")
    for f in sorted(folder.glob("templates/*.json")):
        try:
            tpl = TemplateSpec.model_validate_json(f.read_text(encoding="utf-8"))
            pack.templates[tpl.id] = tpl
        except (ValidationError, ValueError) as e:
            pack.errors.append(f"template {f.stem}: {str(e)[:300]}")
    for e in pack.errors:
        log.warning("pack %s: %s", spec.id, e)
    return pack


class PackRegistry:
    def __init__(self, packs_dir: Path = PACKS_DIR, data_dir: Path = DATA_DIR):
        self.packs_dir = packs_dir
        self.data_dir = data_dir
        self._lock = threading.Lock()
        self._packs: dict[str, Pack] | None = None
        self._listeners: list = []

    # ─── packs ───
    def packs(self) -> dict[str, Pack]:
        if self._packs is None:
            self.reload()
        return self._packs or {}

    def reload(self) -> None:
        packs: dict[str, Pack] = {}
        for root, third_party in ((self.packs_dir, False), (self.installed_dir, True)):
            if not root.is_dir():
                continue
            for d in sorted(root.iterdir()):
                if d.name.startswith(".") or not (d / "pack.json").is_file() or not (p := _load(d)):
                    continue
                if p.spec.id in packs:
                    log.warning("pack %s in %s: a pack with this id is already loaded", p.spec.id, root)
                    continue
                if third_party:
                    p.third_party = True
                    try:
                        p.source = json.loads((d / ".are-source.json").read_text(encoding="utf-8"))
                    except (OSError, ValueError):
                        p.source = {}
                _add_variants(p, self.variants_dir / p.spec.id)
                packs[p.spec.id] = p
        self._packs = packs
        self.changed()

    @property
    def variants_dir(self) -> Path:
        return self.data_dir / "variants"

    @property
    def installed_dir(self) -> Path:
        return self.data_dir / "installed"

    def on_change(self, fn) -> None:
        self._listeners.append(fn)

    def changed(self) -> None:
        for fn in self._listeners:
            try:
                fn()
            except Exception:   # a listener must not break loading
                log.exception("pack change listener failed")

    def tool(self, key: str) -> Tool | None:
        pack, _, tid = key.partition(".")
        p = self.packs().get(pack)
        return p.tools.get(tid) if p else None

    def runtime(self, pack: str, rid: str) -> Runtime | None:
        if "/" in rid:                       # another pack's runtime: "<pack>/<runtime>"
            pack, rid = rid.split("/", 1)
        p = self.packs().get(pack)
        return p.runtimes.get(rid) if p else None

    def templates(self) -> list[tuple[Pack, TemplateSpec]]:
        return [(p, t) for p in self.packs().values() for t in p.templates.values()]

    # ─── state ───
    def _state_path(self) -> Path:
        return self.data_dir / "state.json"

    def state(self) -> dict[str, Any]:
        try:
            return json.loads(self._state_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"runtimes": {}, "tools": {}}

    def _write_state(self, st: dict) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        tmp = self._state_path().with_suffix(".tmp")
        tmp.write_text(json.dumps(st, indent=1, default=str), encoding="utf-8")
        tmp.replace(self._state_path())

    def set_runtime_state(self, rt: Runtime, **fields) -> None:
        with self._lock:
            st = self.state()
            st.setdefault("runtimes", {})[rt.key] = {**st.get("runtimes", {}).get(rt.key, {}), **fields, "updated_at": now()}
            self._write_state(st)
        self.changed()

    def playbook_enabled(self, pack: Pack) -> bool:
        """Whether Ask may follow this pack's playbook: always for packs shipped with ARE, by choice for third parties."""
        return not pack.third_party or bool(self.state().get("packs", {}).get(pack.spec.id, {}).get("playbook_enabled"))

    def set_playbook_enabled(self, pack: Pack, enabled: bool) -> None:
        with self._lock:
            st = self.state()
            st.setdefault("packs", {}).setdefault(pack.spec.id, {})["playbook_enabled"] = bool(enabled)
            self._write_state(st)
        self.changed()

    def runtime_state(self, rt: Runtime) -> dict:
        return self.state().get("runtimes", {}).get(rt.key, {})

    def runtime_image(self, pack: str, rid: str) -> str | None:
        """The built image for this runtime, if it was built from the current runtime.json."""
        rt = self.runtime(pack, rid)
        if not rt:
            return None
        s = self.runtime_state(rt)
        return s.get("image") if s.get("status") == "built" and s.get("hash") == rt.hash else None

    def set_tool_state(self, tool: Tool, **fields) -> None:
        with self._lock:
            st = self.state()
            st.setdefault("tools", {})[tool.key] = {**fields, "updated_at": now()}
            self._write_state(st)
        self.changed()

    def tool_state(self, tool: Tool) -> dict:
        s = self.state().get("tools", {}).get(tool.key, {})
        return s if s.get("hash") == tool.hash else {}   # results for an older version of the tool do not count

    def tool_trust(self, tool: Tool) -> str:
        s = self.tool_state(tool)
        if s.get("status") == "pass":
            return "reproduced" if reproduces(tool) else "tested"
        return "failed" if s.get("status") == "fail" else "untested"


def reproduces(tool: Tool) -> bool:
    """Whether one of the tool's golden tests checks a result the paper itself reports (a verified quote)."""
    d = tool.folder / "tests"
    if not (tool.origin and tool.origin.get("paper_job")) or not d.is_dir():
        return False
    for f in d.glob("*/case.json"):
        try:
            if json.loads(f.read_text(encoding="utf-8")).get("reproduces"):
                return True
        except (OSError, ValueError):
            continue
    return False


_registry: PackRegistry | None = None


def get_registry() -> PackRegistry:
    global _registry
    if _registry is None:
        _registry = PackRegistry()
    return _registry
