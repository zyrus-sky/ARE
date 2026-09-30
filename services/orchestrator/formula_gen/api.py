"""FastAPI router for the formula generation endpoint.

POST /api/agent/formula_gen
  Body: {instruction, schema, selected_range?}
  Returns: {formula?, transform_code?, explanation, requires_sandbox, error?}
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

try:
    from fastapi import APIRouter
    from pydantic import BaseModel, ConfigDict, Field
    FASTAPI_AVAILABLE = True
except ImportError:
    FASTAPI_AVAILABLE = False

from .node import formula_gen_node

if FASTAPI_AVAILABLE:
    router = APIRouter(prefix="/api/agent", tags=["formula-gen"])

    class ColumnSchema(BaseModel):
        name: str
        type: str = "unknown"

    class FormulaGenRequest(BaseModel):
        instruction: str
        # named columns_ in Python ("schema" clashes with a BaseModel attribute); still "schema" in the JSON
        model_config = ConfigDict(populate_by_name=True)
        columns_: List[ColumnSchema] = Field(default_factory=list, alias="schema")
        selected_range: Optional[str] = None

    @router.post("/formula_gen")
    async def generate_formula(body: FormulaGenRequest):
        """Generate a spreadsheet formula or transform code from a plain-English instruction.

        This endpoint is called by the Smart Data Grid AI sidebar.
        It does NOT execute any code — it only generates a formula/snippet
        for the user to preview and optionally apply.
        """
        state: Dict[str, Any] = {
            "instruction": body.instruction,
            "schema": [col.model_dump() for col in body.columns_],
            "selected_range": body.selected_range or "",
            "log_messages": [],
        }
        result = formula_gen_node(state)
        return {
            "formula": result.get("formula"),
            "transform_code": result.get("transform_code"),
            "explanation": result.get("explanation", ""),
            "requires_sandbox": result.get("requires_sandbox", False),
            "error": result.get("formula_gen_error"),
        }
