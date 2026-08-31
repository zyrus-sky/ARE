"""ARE LangGraph Research Orchestrator Engine.

Implements Phase 4 per ARE_build_tasklist.md:
- Task 4.1: Natural language research goal planner
- Task 4.2: Multi-step visual plan graph emitted directly to the canvas
- Task 4.3: Agent-proposed script modification + diff approval human-in-the-loop checkpoint
- Task 4.4: Checkpoint history & audit trail
"""

from __future__ import annotations
import difflib
import os
import sys
import uuid
from typing import Any, Dict, List, Optional

# Ensure project root is on path for absolute imports
_project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

from langgraph.graph import StateGraph, END
from services.sandbox.sessions import IsolatedSandboxSession
from .state import ResearchGraphState, PlanStep, ScriptDiff


import os
from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field


def get_llm():
    """Auto-detect and return the best available LLM."""
    if os.getenv("OPENAI_API_KEY"):
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(model="gpt-4o", temperature=0)
    if os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY"):
        # langchain-google-genai reads GOOGLE_API_KEY by default
        if os.getenv("GEMINI_API_KEY") and not os.getenv("GOOGLE_API_KEY"):
            os.environ["GOOGLE_API_KEY"] = os.environ["GEMINI_API_KEY"]
        from langchain_google_genai import ChatGoogleGenerativeAI
        return ChatGoogleGenerativeAI(model="gemini-2.0-flash", temperature=0)
    # Try local Ollama as last resort
    try:
        from langchain_ollama import ChatOllama
        return ChatOllama(model="llama3", temperature=0)
    except Exception:
        return None


class PlanStepModel(BaseModel):
    id: str = Field(description="A unique ID for the step, e.g. 'step-1'")
    tool: str = Field(description="The tool to execute, e.g. 'descriptive_stats', 'clean_dataset', 'modified_r_script', 'eia_simulation'")
    description: str = Field(description="A short description of what this step does")
    params: dict = Field(description="Parameters to pass to the tool", default_factory=dict)
    status: str = Field(description="Initial status, usually 'pending' or 'needs_approval' for scripts", default="pending")


class PlanResponse(BaseModel):
    plan: list[PlanStepModel]


def _fallback_plan(goal: str) -> list[PlanStep]:
    """Rule-based planner used when no LLM is available."""
    plan: list[PlanStep] = []
    lower = goal.lower()

    if "clean" in lower or "outlier" in lower:
        plan.append({
            "id": "step-1",
            "tool": "clean_dataset",
            "description": "Inspect missing values and prune sensor telemetry anomalies",
            "params": {"clean_strategy": "median_impute"},
            "status": "pending",
        })

    plan.append({
        "id": f"step-{len(plan) + 1}",
        "tool": "descriptive_stats",
        "description": "Compute distribution statistics and correlation matrix in isolated sandbox",
        "params": {"dataset_csv_path": "sensor_data.csv", "dataset_name": "sensor_data.csv"},
        "status": "pending",
    })

    if any(kw in lower for kw in ("custom", "modify", "script", "simulation", "canopy", "microclimate")):
        plan.append({
            "id": f"step-{len(plan) + 1}",
            "tool": "modified_r_script",
            "description": "Run modified R canopy dispersion model with updated parameters",
            "params": {"language": "r"},
            "status": "needs_approval",
        })

    if any(kw in lower for kw in ("report", "eia", "summary")):
        plan.append({
            "id": f"step-{len(plan) + 1}",
            "tool": "generate_eia_report",
            "description": "Generate Environmental Impact Assessment report",
            "params": {"region_name": "Study Area", "impact_factors": ["canopy", "microclimate", "ndvi"]},
            "status": "pending",
        })

    return plan


def plan_generator_node(state: ResearchGraphState) -> dict[str, Any]:
    """Translates user natural language goal into multi-step execution plan.

    Uses an LLM when available, falls back to rule-based planning otherwise.
    """
    goal = state.get("goal", "")
    log = list(state.get("log_messages", []))

    llm = get_llm()

    if llm is not None:
        log.append(f"[PLANNER] Decomposing research goal via LLM: '{goal}'")
        try:
            structured_llm = llm.with_structured_output(PlanResponse)
            prompt = ChatPromptTemplate.from_messages([
                ("system",
                 "You are an agentic research assistant for environmental / ecological research. "
                 "Create a concrete execution plan to achieve the user's research goal. "
                 "Available tools: descriptive_stats, clean_dataset, modified_r_script (set status='needs_approval'), "
                 "generate_eia_report, simulate_canopy_microclimate, transcribe_audio, diarize_audio. "
                 "Return a JSON plan with step IDs, tool names, descriptions, params, and status."),
                ("user", "Goal: {goal}")
            ])
            chain = prompt | structured_llm
            response = chain.invoke({"goal": goal})

            plan: list[PlanStep] = []
            for s in response.plan:
                plan.append({
                    "id": s.id,
                    "tool": s.tool,
                    "description": s.description,
                    "params": s.params,
                    "status": s.status,
                })
            log.append(f"[PLANNER] LLM constructed plan with {len(plan)} execution steps.")
        except Exception as e:
            log.append(f"[PLANNER] LLM failed ({e}), falling back to rule-based planner.")
            plan = _fallback_plan(goal)
    else:
        log.append(f"[PLANNER] No LLM configured — using rule-based planner for: '{goal}'")
        plan = _fallback_plan(goal)

    log.append(f"[PLANNER] Final plan has {len(plan)} steps.")
    return {
        "plan": plan,
        "current_step_idx": 0,
        "log_messages": log,
    }


class ScriptDiffResponse(BaseModel):
    file_name: str = Field(description="The name of the file to be modified")
    language: str = Field(description="The language of the script (e.g., 'r', 'python')")
    new_script: str = Field(description="The complete new modified script")
    rationale: str = Field(description="The reasoning behind the proposed changes")

def diff_evaluator_node(state: ResearchGraphState) -> dict[str, Any]:
    """Generates visual diff when script modification is proposed (Task 4.3)."""
    plan = state.get("plan", [])
    log = list(state.get("log_messages", []))
    goal = state.get("goal", "")

    # If diff was already generated, preserve it upon approval resumption
    if state.get("proposed_diff"):
        diff_obj = dict(state["proposed_diff"])
        if state.get("diff_approved"):
            diff_obj["approved"] = True
        return {
            "proposed_diff": diff_obj,
            "log_messages": log,
        }

    # Check if any step requires script modification
    for step in plan:
        if step.get("tool") == "modified_r_script" and not state.get("diff_approved"):
            old_code = """# Baseline R dispersion model
data <- read.csv("sensor_data.csv")
model <- lm(ndvi ~ temperature + moisture, data=data)
summary(model)
"""
            llm = get_llm()

            if llm is not None:
                log.append("[SECURITY CHECKPOINT] Agent proposing script modification using LLM...")
                try:
                    structured_llm = llm.with_structured_output(ScriptDiffResponse)
                    prompt = ChatPromptTemplate.from_messages([
                        ("system",
                         "You are an expert data scientist. Modify the following R script to achieve "
                         "the user's goal. Return the complete modified script and a rationale.\n\n"
                         "Old Script:\n{old_code}"),
                        ("user", "Goal: {goal}")
                    ])
                    chain = prompt | structured_llm
                    response = chain.invoke({"old_code": old_code, "goal": goal})
                    new_code = response.new_script
                    file_name = response.file_name
                    rationale = response.rationale
                    language = response.language
                except Exception as e:
                    log.append(f"[SECURITY CHECKPOINT] LLM diff generation failed ({e}), using example diff.")
                    new_code = None
            else:
                log.append("[SECURITY CHECKPOINT] No LLM available — generating example diff.")
                new_code = None

            # Fallback diff if LLM unavailable or failed
            if new_code is None:
                new_code = """# Agent-Modified R dispersion model with outlier pruning
data <- read.csv("sensor_data.csv")
clean_data <- data[data$measurement < 500, ]
model <- lm(ndvi ~ temperature + moisture + wind_vector, data=clean_data)
summary(model)
png("dispersion_fit.png")
plot(model)
dev.off()
"""
                file_name = "agent_proposed_model.R"
                rationale = "Filtered sensor telemetry outliers (>500) and added wind_vector covariate to the linear model."
                language = "r"

            diff_lines = list(difflib.unified_diff(
                old_code.splitlines(keepends=True),
                new_code.splitlines(keepends=True),
                fromfile="baseline_model.R",
                tofile=file_name,
            ))
            diff_text = "".join(diff_lines)

            diff_obj: ScriptDiff = {
                "file_name": file_name,
                "language": language,
                "old_script": old_code,
                "new_script": new_code,
                "diff_text": diff_text,
                "rationale": rationale,
                "approved": False,
            }

            log.append("[SECURITY CHECKPOINT] Agent proposed script modification — diff approval required before sandbox run.")
            return {
                "proposed_diff": diff_obj,
                "log_messages": log,
            }

    return {"proposed_diff": None, "log_messages": log}


from services.orchestrator.tools import execute_tool

def sandbox_executor_node(state: ResearchGraphState) -> dict[str, Any]:
    """Executes approved plan steps in the Phase 3 isolated sandbox or tools."""
    plan = list(state.get("plan", []))
    log = list(state.get("log_messages", []))
    artifacts = list(state.get("artifacts", []))

    for step in plan:
        if step.get("status") == "completed":
            continue

        if step.get("status") == "needs_approval" and not state.get("diff_approved", False):
            log.append(f"[EXEC] Step '{step['id']}' blocked pending user diff approval.")
            continue

        step["status"] = "running"
        tool_name = step.get("tool")
        log.append(f"[SANDBOX] Executing tool '{tool_name}'...")
        
        # Execute tool via registry
        try:
            params = step.get("params", {})
            if tool_name == "modified_r_script":
                # Special handling for agent-proposed modified scripts
                diff = state.get("proposed_diff") or {}
                script_code = diff.get("new_script")
                language = diff.get("language", "r")
                
                if script_code:
                    with IsolatedSandboxSession(timeout=10.0) as session:
                        res = session.run_code(
                            code=script_code,
                            language=language,
                        )
                        result = res.to_dict()
                else:
                    result = {"error": "No modified script found in state."}
            else:
                result_str = execute_tool(tool_name, params)
                try:
                    import json
                    result = json.loads(result_str)
                except Exception:
                    result = {"output": result_str}
                    
            step["status"] = "completed"
            step["result"] = result
            log.append(f"[SANDBOX] Tool '{tool_name}' executed successfully.")
        except Exception as e:
            step["status"] = "error"
            step["result"] = {"error": str(e)}
            log.append(f"[SANDBOX] Error executing '{tool_name}': {e}")

    return {
        "plan": plan,
        "log_messages": log,
        "artifacts": artifacts,
    }


def canvas_graph_emitter_node(state: ResearchGraphState) -> dict[str, Any]:
    """Generates visual canvas workflow nodes and execution edges (Task 4.2)."""
    plan = state.get("plan", [])
    nodes = []
    edges = []

    start_x = 260.0
    start_y = -80.0

    for i, step in enumerate(plan):
        node_id = f"agent-step-{step['id']}"
        status_prefix = "✓ " if step["status"] == "completed" else "⏳ " if step["status"] == "running" else "⚠ " if step["status"] == "needs_approval" else ""

        nodes.append({
            "id": node_id,
            "type": "agent_flow",
            "label": f"{status_prefix}{step['tool'].replace('_', ' ').title()}",
            "sublabel": step["description"][:30] + "…",
            "x": start_x + (i * 260.0),
            "y": start_y + (i * 30.0),
            "width": 220,
            "height": 86,
            "embedded": True,
            "skipped": False,
        })

        if i > 0:
            edges.append({
                "fromId": f"agent-step-{plan[i - 1]['id']}",
                "toId": node_id,
                "similarity": 0.99,
                "contributingTerms": ["workflow_pipeline", "execution_dependency"],
            })

    return {
        "canvas_nodes": nodes,
        "canvas_edges": edges,
        "completed": all(s.get("status") == "completed" for s in plan),
    }


def create_agent_graph() -> StateGraph:
    """Builds and compiles the LangGraph state machine."""
    workflow = StateGraph(ResearchGraphState)

    workflow.add_node("planner", plan_generator_node)
    workflow.add_node("diff_evaluator", diff_evaluator_node)
    workflow.add_node("sandbox_executor", sandbox_executor_node)
    workflow.add_node("canvas_visualizer", canvas_graph_emitter_node)

    workflow.set_entry_point("planner")
    workflow.add_edge("planner", "diff_evaluator")
    workflow.add_edge("diff_evaluator", "sandbox_executor")
    workflow.add_edge("sandbox_executor", "canvas_visualizer")
    workflow.add_edge("canvas_visualizer", END)

    return workflow.compile()
