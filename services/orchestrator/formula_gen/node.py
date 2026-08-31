"""Formula generation LangGraph node.

Translates plain-English instructions like
  "sum column Revenue where Region = North"
into:
  - A Univer-compatible spreadsheet formula  (=SUMIF(...))  for simple ops
  - A Pandas / DuckDB Python snippet         (for complex multi-step transforms)

Uses the same get_llm() factory as the main orchestrator (engine.py)
so it inherits whatever LLM is configured — no separate model needed.
"""

from __future__ import annotations

import os
import re
import sys
from typing import Any, Optional

# Ensure project root on path
_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
if _root not in sys.path:
    sys.path.insert(0, _root)

try:
    from langchain_core.prompts import ChatPromptTemplate
    from pydantic import BaseModel, Field
    LANGCHAIN_AVAILABLE = True
except ImportError:
    LANGCHAIN_AVAILABLE = False


# ---------------------------------------------------------------------------
# Pydantic response schema
# ---------------------------------------------------------------------------

if LANGCHAIN_AVAILABLE:
    class FormulaGenResponse(BaseModel):
        formula: Optional[str] = Field(
            default=None,
            description="A Univer-compatible spreadsheet formula string (e.g. =SUMIF(A:A,\"North\",B:B)). "
                        "Include the leading '='. Leave null if a code snippet is more appropriate."
        )
        transform_code: Optional[str] = Field(
            default=None,
            description="A Python code snippet using pandas or duckdb for operations too complex for a "
                        "spreadsheet formula. Leave null if a formula is sufficient."
        )
        explanation: str = Field(
            description="One sentence explaining what the formula or code does."
        )
        requires_sandbox: bool = Field(
            default=False,
            description="True only when transform_code must be executed in the ARE sandbox "
                        "(i.e., it mutates data or runs external code). "
                        "False for formula-only or read-only pandas ops."
        )

_SYSTEM_PROMPT = """\
You are an expert data analyst assistant embedded inside ARE (Agentic Research Engine).
The user is working with a spreadsheet/table. Their instruction describes a data operation.

RULES:
1. For simple aggregations, lookups, and conditionals — prefer a Univer-compatible
   spreadsheet formula (Excel-style: =SUM, =SUMIF, =AVERAGE, =VLOOKUP, =FILTER, etc.).
2. For complex multi-column transforms, joins, reshaping, or statistical ops —
   write a concise pandas/duckdb Python snippet that operates on a DataFrame variable
   named `df` and writes the result back to `df` or a new column.
3. Never generate both a formula AND code; choose the most appropriate one.
4. If the code snippet would need to write files, make network calls, or use os/subprocess,
   set requires_sandbox=True; otherwise set it to False.
5. Be concise. The explanation must be one sentence.

Dataset schema (column names and types):
{schema}

Selected range (if any):
{selected_range}
"""


# ---------------------------------------------------------------------------
# LangGraph node
# ---------------------------------------------------------------------------

def formula_gen_node(state: dict[str, Any]) -> dict[str, Any]:
    """LangGraph node: generate formula or transform code from instruction.

    Expected state keys:
        instruction (str):    User's plain-English request.
        schema (list[dict]):  [{name, type}, ...] column schema.
        selected_range (str): Optional spreadsheet range string (e.g. 'A1:C10').

    Returns state update with:
        formula (str | None)
        transform_code (str | None)
        explanation (str)
        requires_sandbox (bool)
        formula_gen_error (str | None)
    """
    instruction: str = state.get("instruction", "")
    schema: list = state.get("schema", [])
    selected_range: str = state.get("selected_range", "")
    log: list[str] = list(state.get("log_messages", []))

    schema_text = "\n".join(
        f"  - {col.get('name', '?')} ({col.get('type', 'unknown')})"
        for col in schema
    ) or "  (schema not provided)"

    # -----------------------------------------------------------------------
    # Try LLM first
    # -----------------------------------------------------------------------
    if LANGCHAIN_AVAILABLE:
        from services.orchestrator.graph.engine import get_llm
        llm = get_llm()

        if llm is not None:
            try:
                structured_llm = llm.with_structured_output(FormulaGenResponse)
                prompt = ChatPromptTemplate.from_messages([
                    ("system", _SYSTEM_PROMPT),
                    ("user", "Instruction: {instruction}"),
                ])
                chain = prompt | structured_llm
                response: FormulaGenResponse = chain.invoke({
                    "instruction": instruction,
                    "schema": schema_text,
                    "selected_range": selected_range or "not specified",
                })
                log.append(f"[FORMULA_GEN] LLM generated {'formula' if response.formula else 'code'}: {response.explanation}")
                return {
                    "formula": response.formula,
                    "transform_code": response.transform_code,
                    "explanation": response.explanation,
                    "requires_sandbox": response.requires_sandbox,
                    "formula_gen_error": None,
                    "log_messages": log,
                }
            except Exception as exc:
                log.append(f"[FORMULA_GEN] LLM failed ({exc}), using rule-based fallback.")

    # -----------------------------------------------------------------------
    # Rule-based fallback
    # -----------------------------------------------------------------------
    result = _rule_based_formula(instruction, schema)
    log.append(f"[FORMULA_GEN] Rule-based: {result['explanation']}")
    return {**result, "log_messages": log}


def _rule_based_formula(instruction: str, schema: list) -> dict:
    """Minimal regex-based fallback for common aggregation patterns."""
    text = instruction.lower().strip()
    col_names = [c.get("name", "") for c in schema]

    # sum <col>
    m = re.search(r"sum\s+(?:column\s+)?(\w+)", text)
    if m:
        col = _best_match(m.group(1), col_names)
        return {
            "formula": f"=SUM({col}:{col})",
            "transform_code": None,
            "explanation": f"Sum all values in column {col}.",
            "requires_sandbox": False,
            "formula_gen_error": None,
        }

    # average / mean <col>
    m = re.search(r"(?:average|mean)\s+(?:column\s+)?(\w+)", text)
    if m:
        col = _best_match(m.group(1), col_names)
        return {
            "formula": f"=AVERAGE({col}:{col})",
            "transform_code": None,
            "explanation": f"Average of column {col}.",
            "requires_sandbox": False,
            "formula_gen_error": None,
        }

    # count <col>
    m = re.search(r"count\s+(?:column\s+)?(\w+)", text)
    if m:
        col = _best_match(m.group(1), col_names)
        return {
            "formula": f"=COUNTA({col}:{col})",
            "transform_code": None,
            "explanation": f"Count non-empty values in column {col}.",
            "requires_sandbox": False,
            "formula_gen_error": None,
        }

    # sort by <col>
    m = re.search(r"sort\s+(?:by\s+)?(?:column\s+)?(\w+)", text)
    if m:
        col = _best_match(m.group(1), col_names)
        return {
            "formula": None,
            "transform_code": f"df = df.sort_values('{col}')",
            "explanation": f"Sort the table by column {col} ascending.",
            "requires_sandbox": False,
            "formula_gen_error": None,
        }

    # Generic fallback
    return {
        "formula": None,
        "transform_code": None,
        "explanation": "Could not parse instruction. Please try with an LLM configured.",
        "requires_sandbox": False,
        "formula_gen_error": "No LLM available and instruction did not match known patterns.",
    }


def _best_match(token: str, col_names: list[str]) -> str:
    """Return the column name that best matches the token (case-insensitive)."""
    token_lower = token.lower()
    for col in col_names:
        if col.lower() == token_lower:
            return col
    # Partial match
    for col in col_names:
        if token_lower in col.lower():
            return col
    # Fall back to token itself (user might mean a column letter like A/B)
    return token.upper()
