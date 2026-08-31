"""ARE Similarity Toggle Manager.

Implements Task 2.4 per ARE_build_tasklist.md and ARE_architecture_v2.md §4A.1:
- Global session toggle (default ON: 'Auto-embed & cluster new drops').
- Per-drop override check ('Skip embedding for this item').
- On-demand manual embedding of previously-skipped nodes.
"""

from __future__ import annotations
import json
from pathlib import Path
from typing import Any, Dict, Optional
from .embed import generate_embedding
from .store import VectorStore

CONFIG_PATH = Path.home() / ".are" / "config.json"


class SimilarityToggleManager:
    """Manages global and per-node similarity clustering states."""

    def __init__(self, config_path: Path = CONFIG_PATH):
        self.config_path = config_path
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        self.auto_embed_enabled: bool = True
        self._load_config()

    def _load_config(self):
        if self.config_path.exists():
            try:
                with open(self.config_path, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
                    self.auto_embed_enabled = cfg.get("auto_embed_enabled", True)
            except Exception:
                self.auto_embed_enabled = True

    def _save_config(self):
        try:
            with open(self.config_path, "w", encoding="utf-8") as f:
                json.dump({"auto_embed_enabled": self.auto_embed_enabled}, f, indent=2)
        except Exception:
            pass

    def set_global_toggle(self, enabled: bool) -> bool:
        """Sets the global session toggle for automatic embedding on drop."""
        self.auto_embed_enabled = bool(enabled)
        self._save_config()
        return self.auto_embed_enabled

    def should_embed_item(self, per_drop_skip: bool = False) -> bool:
        """Evaluates whether a dropped file should be embedded.

        Rule (§4A.1):
        - If global toggle is OFF -> skip.
        - If per-drop skip is TRUE -> skip.
        - Otherwise -> embed.
        """
        if not self.auto_embed_enabled:
            return False
        if per_drop_skip:
            return False
        return True

    def process_node_drop(
        self,
        node_id: str,
        file_path_or_content: str,
        label: str,
        vector_store: VectorStore,
        per_drop_skip: bool = False,
        namespace: str = "workspace",
    ) -> dict[str, Any]:
        """Processes a dropped dataset according to similarity toggle rules."""
        should_embed = self.should_embed_item(per_drop_skip=per_drop_skip)

        if should_embed:
            vector, summary = generate_embedding(file_path_or_content)
            record = vector_store.add_node_vector(
                node_id=node_id,
                vector=vector,
                label=label,
                text_summary=summary,
                namespace=namespace,
                embedded=True,
                skipped=False,
                metadata={"file_path": str(file_path_or_content)},
            )
            return {
                "id": node_id,
                "embedded": True,
                "skipped": False,
                "vector": vector,
                "summary": summary,
            }
        else:
            # Placed as un-analyzed / skipped node
            dummy_vector = [0.0] * 384
            summary = f"Raw un-analyzed data: {label}"
            record = vector_store.add_node_vector(
                node_id=node_id,
                vector=dummy_vector,
                label=label,
                text_summary=summary,
                namespace=namespace,
                embedded=False,
                skipped=True,
                metadata={"file_path": str(file_path_or_content), "unembedded_reason": "toggle_or_user_skip"},
            )
            return {
                "id": node_id,
                "embedded": False,
                "skipped": True,
                "vector": None,
                "summary": summary,
            }

    def manual_embed_node(
        self,
        node_id: str,
        file_path_or_content: str,
        label: str,
        vector_store: VectorStore,
        namespace: str = "workspace",
    ) -> dict[str, Any]:
        """Executes manual on-demand embedding for a previously-skipped node (§4A.1 step 4)."""
        vector, summary = generate_embedding(file_path_or_content)
        record = vector_store.add_node_vector(
            node_id=node_id,
            vector=vector,
            label=label,
            text_summary=summary,
            namespace=namespace,
            embedded=True,
            skipped=False,
            metadata={"file_path": str(file_path_or_content), "manually_triggered": True},
        )
        return {
            "id": node_id,
            "embedded": True,
            "skipped": False,
            "vector": vector,
            "summary": summary,
        }
