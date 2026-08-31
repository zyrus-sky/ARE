"""ARE Orchestrator — Tool Registry.

Dynamically loads and registers tools from sandbox services and plugins
so the LangGraph engine can execute them by name.
"""

from typing import Callable, Dict
import importlib
import os
import sys

# Map tool names to python functions
AVAILABLE_TOOLS: Dict[str, Callable] = {}


# --- Sandbox Tools ---
try:
    from services.sandbox.tools.descriptive_stats import run_descriptive_analysis
    AVAILABLE_TOOLS['descriptive_stats'] = run_descriptive_analysis
except ImportError as e:
    print(f"[tools] Could not load descriptive_stats: {e}")


# --- EIA Environmental Plugin Tools ---
try:
    # The plugin directory uses a hyphenated name which isn't a valid Python
    # identifier, so we use importlib with a spec loader instead.
    plugins_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "plugins"))
    eia_plugin_dir = os.path.join(plugins_dir, "eia-environmental")

    if os.path.isdir(eia_plugin_dir):
        spec = importlib.util.spec_from_file_location(
            "eia_environmental_agent_tools",
            os.path.join(eia_plugin_dir, "agent_tools.py"),
        )
        if spec and spec.loader:
            eia_tools = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(eia_tools)

            AVAILABLE_TOOLS['generate_eia_report'] = eia_tools.generate_eia_report
            AVAILABLE_TOOLS['simulate_canopy_microclimate'] = eia_tools.simulate_canopy_microclimate
except Exception as e:
    print(f"[tools] Warning: Failed to load EIA plugin tools: {e}")


# --- Transcription Tools ---
try:
    from services.transcription.transcribe import transcribe_audio
    from services.transcription.diarize import diarize_audio
    AVAILABLE_TOOLS['transcribe_audio'] = transcribe_audio
    AVAILABLE_TOOLS['diarize_audio'] = diarize_audio
except ImportError as e:
    print(f"[tools] Could not load transcription tools: {e}")


def execute_tool(tool_name: str, params: dict) -> str:
    """Executes a registered tool by name.

    Returns the string result, or an error message if the tool
    is missing or raises.
    """
    if tool_name not in AVAILABLE_TOOLS:
        available = ", ".join(AVAILABLE_TOOLS.keys()) or "(none)"
        return f"Error: Tool '{tool_name}' not found. Available: {available}"

    try:
        result = AVAILABLE_TOOLS[tool_name](**params)
        return str(result)
    except Exception as e:
        return f"Error executing tool '{tool_name}': {e}"
