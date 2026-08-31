"""ARE LangGraph Agent State Definition.

Implements Phase 4 state schema per ARE_architecture_v2.md §4B and ARE_build_tasklist.md:
Tracks research goal, planned steps, sandboxed tool outputs, human-in-the-loop
diff approval state, and canvas visualization elements.
"""

from __future__ import annotations
from typing import Any, Dict, List, Literal, Optional, TypedDict


class PlanStep(TypedDict, total=False):
    id: str
    tool: str
    description: str
    params: dict[str, Any]
    status: Literal["pending", "running", "completed", "needs_approval", "failed"]
    result: Optional[dict[str, Any]]
    error: Optional[str]


class ScriptDiff(TypedDict):
    file_name: str
    language: str
    old_script: str
    new_script: str
    diff_text: str
    rationale: str
    approved: bool


class ResearchGraphState(TypedDict, total=False):
    # Research Objective
    goal: str
    session_id: str

    # Execution Plan
    plan: list[PlanStep]
    current_step_idx: int

    # Human-in-the-Loop Diff Approval Checkpoint (Task 4.3 / §4B step 3)
    proposed_diff: Optional[ScriptDiff]
    diff_approved: bool

    # Canvas Visual Plan Graph (Task 4.2 / §4B step 6)
    canvas_nodes: list[dict[str, Any]]
    canvas_edges: list[dict[str, Any]]

    # Execution Audit Trail & Logs
    log_messages: list[str]
    artifacts: list[dict[str, Any]]
    completed: bool
