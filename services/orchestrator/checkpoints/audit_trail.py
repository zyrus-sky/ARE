"""ARE Agent Audit Trail & Checkpoint Manager.

Implements Task 4.4 per ARE_build_tasklist.md:
Captures every agent execution step, diff approval decision, and sandbox outcome
for auditable scientific provenance and replay testing.
"""

from __future__ import annotations
import json
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

DEFAULT_AUDIT_DIR = Path.home() / ".are" / "audit_trails"


class AuditTrailManager:
    """Manages persistent checkpointing of agent planning and execution."""

    def __init__(self, storage_dir: Path = DEFAULT_AUDIT_DIR):
        self.storage_dir = storage_dir
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self._checkpoints: dict[str, list[dict[str, Any]]] = {}

    def record_step(self, session_id: str, node_name: str, state_snapshot: dict[str, Any]):
        """Records an execution checkpoint."""
        if session_id not in self._checkpoints:
            self._checkpoints[session_id] = []

        entry = {
            "timestamp": time.time(),
            "node_name": node_name,
            "step_count": len(self._checkpoints[session_id]),
            "plan_summary": [
                {"id": s.get("id"), "tool": s.get("tool"), "status": s.get("status")}
                for s in state_snapshot.get("plan", [])
            ],
            "diff_present": state_snapshot.get("proposed_diff") is not None,
            "diff_approved": state_snapshot.get("diff_approved", False),
            "log_messages": list(state_snapshot.get("log_messages", [])),
        }

        self._checkpoints[session_id].append(entry)
        self._persist_session(session_id)

    def _persist_session(self, session_id: str):
        file_path = self.storage_dir / f"{session_id}.json"
        try:
            with open(file_path, "w", encoding="utf-8") as f:
                json.dump(self._checkpoints[session_id], f, indent=2)
        except Exception:
            pass

    def get_session_trail(self, session_id: str) -> list[dict[str, Any]]:
        """Retrieves checkpoint trajectory for replay or audit inspection."""
        if session_id in self._checkpoints:
            return self._checkpoints[session_id]

        file_path = self.storage_dir / f"{session_id}.json"
        if file_path.exists():
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                return []
        return []
