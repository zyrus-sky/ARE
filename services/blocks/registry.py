"""Registered paper blocks (S6): one folder per block under data/blocks/registry/<id>/.

    block.json          manifest v3 (BlockManifest)
    are_block.py        the adapter (services/blocks/adapter.py contract)
    method_card.json    the paper's Method Card
    verification.json   L0/L1 results, the image, the commit and the adapter hash
    lockfile.txt        pip freeze of the image, when known
"""

from __future__ import annotations

import json
import re
import shutil
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from services.blocks import adapter
from services.common.are_types import BlockManifest

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ROOT = _PROJECT_ROOT / "data" / "blocks" / "registry"
TRUST_ORDER = ["modified", "unverified", "smoke", "example", "reproduced"]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def block_id_for(paper: dict | None, repo_slug: str, task: str | None) -> str:
    """``paper.<arxiv id or repo>.<task>``, lowercase and filesystem-safe."""
    ident = (paper or {}).get("arxiv") or repo_slug
    parts = ["paper", ident, task or "method"]
    return ".".join(re.sub(r"[^a-z0-9-]+", "-", str(p).lower()).strip("-")[:40] or "x" for p in parts)


class BlockRegistry:
    def __init__(self, root: Path = DEFAULT_ROOT):
        self.root = root
        self._lock = threading.Lock()
        self._listeners: list = []

    def on_change(self, fn) -> None:
        self._listeners.append(fn)

    def _changed(self) -> None:
        for fn in self._listeners:
            fn()

    def _dir(self, block_id: str) -> Path:
        if not re.fullmatch(r"[a-z0-9][a-z0-9.\-]{0,160}", block_id):
            raise KeyError(block_id)
        return self.root / block_id

    def save(self, manifest: BlockManifest, code: str, method_card: dict | None, verification: dict,
             lockfile: str = "") -> BlockManifest:
        d = self._dir(manifest.id)
        with self._lock:
            d.mkdir(parents=True, exist_ok=True)
            (d / adapter.ADAPTER_NAME).write_text(code, encoding="utf-8")
            if method_card is not None:
                (d / "method_card.json").write_text(json.dumps(method_card, indent=1, default=str), encoding="utf-8")
            (d / "verification.json").write_text(json.dumps(verification, indent=1, default=str), encoding="utf-8")
            if lockfile:
                (d / "lockfile.txt").write_text(lockfile, encoding="utf-8")
            (d / "block.json").write_text(manifest.model_dump_json(indent=1), encoding="utf-8")
        self._changed()
        return manifest

    def get(self, block_id: str) -> BlockManifest | None:
        try:
            return BlockManifest.model_validate_json((self._dir(block_id) / "block.json").read_text(encoding="utf-8"))
        except (KeyError, OSError, ValueError):
            return None

    def adapter_code(self, block_id: str) -> str:
        return (self._dir(block_id) / adapter.ADAPTER_NAME).read_text(encoding="utf-8")

    def verification(self, block_id: str) -> dict:
        try:
            return json.loads((self._dir(block_id) / "verification.json").read_text(encoding="utf-8"))
        except (KeyError, OSError, ValueError):
            return {}

    def method_card(self, block_id: str) -> dict | None:
        try:
            return json.loads((self._dir(block_id) / "method_card.json").read_text(encoding="utf-8"))
        except (KeyError, OSError, ValueError):
            return None

    def list(self) -> list[BlockManifest]:
        if not self.root.is_dir():
            return []
        return [m for d in sorted(self.root.iterdir()) if d.is_dir() and (m := self.get(d.name))]

    def update_adapter(self, block_id: str, code: str) -> BlockManifest:
        """A hand edit: the block stays usable but is marked "modified" until it is verified again."""
        m = self.get(block_id)
        if not m:
            raise KeyError(block_id)
        compile(code, adapter.ADAPTER_NAME, "exec")   # SyntaxError reaches the caller
        m.trust = {**m.trust, "level": "modified", "adapter": adapter.adapter_hash(code), "edited_at": _now()}
        m.version = f"{m.version.split('+')[0]}+{adapter.adapter_hash(code)[:8]}"
        d = self._dir(block_id)
        with self._lock:
            (d / adapter.ADAPTER_NAME).write_text(code, encoding="utf-8")
            (d / "block.json").write_text(m.model_dump_json(indent=1), encoding="utf-8")
        self._changed()
        return m

    def set_verification(self, block_id: str, verification: dict) -> BlockManifest:
        m = self.get(block_id)
        if not m:
            raise KeyError(block_id)
        code = self.adapter_code(block_id)
        m.trust = {"level": verification.get("trust", "unverified"), "report": "verification.json",
                   "adapter": adapter.adapter_hash(code), "verified_at": _now()}
        d = self._dir(block_id)
        with self._lock:
            (d / "verification.json").write_text(json.dumps(verification, indent=1, default=str), encoding="utf-8")
            (d / "block.json").write_text(m.model_dump_json(indent=1), encoding="utf-8")
        self._changed()
        return m

    def delete(self, block_id: str) -> bool:
        d = self._dir(block_id)
        if not d.is_dir():
            return False
        with self._lock:
            shutil.rmtree(d)
        self._changed()
        return True

    def summary(self, m: BlockManifest) -> dict[str, Any]:
        v = self.verification(m.id)
        return {"manifest": m.model_dump(), "verification": v}


_registry: BlockRegistry | None = None


def get_registry() -> BlockRegistry:
    global _registry
    if _registry is None:
        _registry = BlockRegistry()
    return _registry
