"""Unit tests for Phase 4 — LangGraph Agent Orchestration.

Verifies:
- Task 4.1: Natural language research goal dispatch & single-step execution
- Task 4.2: Multi-step planning emitting visual workflow graph to canvas
- Task 4.3: Agent-proposed script modification + diff approval human-in-the-loop checkpoint
- Task 4.4: LangGraph checkpointing & audit trail
"""

import tempfile
from pathlib import Path
from services.orchestrator.graph.engine import create_agent_graph
from services.orchestrator.checkpoints.audit_trail import AuditTrailManager


def test_agent_single_step_planning():
    graph = create_agent_graph()
    initial_state = {
        "goal": "run descriptive stats on telemetry dataset",
        "session_id": "test-session-1",
        "log_messages": [],
    }

    final_state = graph.invoke(initial_state)
    plan = final_state["plan"]

    assert len(plan) >= 1
    assert plan[0]["tool"] == "descriptive_stats"
    assert plan[0]["status"] == "completed"
    assert any("[PLANNER]" in msg for msg in final_state["log_messages"])


def test_agent_multi_step_canvas_plan_graph():
    graph = create_agent_graph()
    initial_state = {
        "goal": "clean anomalies and run descriptive stats on sensor data",
        "session_id": "test-session-2",
        "log_messages": [],
    }

    final_state = graph.invoke(initial_state)
    plan = final_state["plan"]
    canvas_nodes = final_state["canvas_nodes"]
    canvas_edges = final_state["canvas_edges"]

    # Verify 2+ steps planned
    assert len(plan) >= 2
    assert len(canvas_nodes) >= 2
    # Verify visual workflow graph edges created for canvas
    assert len(canvas_edges) >= 1
    assert canvas_edges[0]["fromId"] == canvas_nodes[0]["id"]
    assert canvas_edges[0]["toId"] == canvas_nodes[1]["id"]


def test_agent_script_modification_diff_approval_barrier():
    graph = create_agent_graph()

    # Request requiring script modification
    initial_state = {
        "goal": "run custom simulation script with modified covariates",
        "session_id": "test-session-3",
        "diff_approved": False,  # User has NOT approved yet
        "log_messages": [],
    }

    state_waiting_approval = graph.invoke(initial_state)

    # Verify diff was generated
    diff = state_waiting_approval.get("proposed_diff")
    assert diff is not None
    assert "agent_proposed_model.R" in diff["file_name"]
    assert "diff_text" in diff
    assert len(diff["diff_text"]) > 0
    assert diff["approved"] is False

    # Verify the unapproved step was blocked
    unapproved_step = next(s for s in state_waiting_approval["plan"] if s["tool"] == "modified_r_script")
    assert unapproved_step["status"] == "needs_approval"

    # Now simulate user approving the diff
    approved_state = dict(state_waiting_approval)
    approved_state["diff_approved"] = True
    approved_state["log_messages"].append("[USER] Diff approved by researcher.")

    # Run remaining execution
    final_state = graph.invoke(approved_state)
    completed_step = next(s for s in final_state["plan"] if s["tool"] == "modified_r_script")
    assert completed_step["status"] == "completed"


def test_audit_trail_checkpointing():
    with tempfile.TemporaryDirectory() as tmpdir:
        audit_mgr = AuditTrailManager(storage_dir=Path(tmpdir))
        session_id = "audit-test-session"

        state_snap1 = {
            "plan": [{"id": "s1", "tool": "descriptive_stats", "status": "pending"}],
            "log_messages": ["Initialized goal"],
        }
        audit_mgr.record_step(session_id, "planner", state_snap1)

        state_snap2 = {
            "plan": [{"id": "s1", "tool": "descriptive_stats", "status": "completed"}],
            "log_messages": ["Initialized goal", "Completed sandbox execution"],
        }
        audit_mgr.record_step(session_id, "sandbox_executor", state_snap2)

        trail = audit_mgr.get_session_trail(session_id)
        assert len(trail) == 2
        assert trail[0]["node_name"] == "planner"
        assert trail[1]["node_name"] == "sandbox_executor"
        assert trail[1]["plan_summary"][0]["status"] == "completed"
