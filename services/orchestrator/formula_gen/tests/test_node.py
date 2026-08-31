"""Tests for formula_gen_node — rule-based fallback (no LLM required)."""

from __future__ import annotations

import os
import sys

import pytest

_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))
if _root not in sys.path:
    sys.path.insert(0, _root)

from services.orchestrator.formula_gen.node import formula_gen_node


SCHEMA = [
    {"name": "Revenue", "type": "float"},
    {"name": "Region", "type": "string"},
    {"name": "Units", "type": "integer"},
]


def _run(instruction: str, schema=SCHEMA) -> dict:
    return formula_gen_node({
        "instruction": instruction,
        "schema": schema,
        "selected_range": "",
        "log_messages": [],
    })


def test_sum_generates_formula():
    result = _run("sum column Revenue")
    assert result["formula"] is not None
    assert "SUM" in result["formula"].upper()
    assert result["transform_code"] is None
    assert not result["requires_sandbox"]


def test_average_generates_formula():
    result = _run("average Units")
    assert result["formula"] is not None
    assert "AVERAGE" in result["formula"].upper()


def test_count_generates_formula():
    result = _run("count Region")
    assert result["formula"] is not None
    assert "COUNT" in result["formula"].upper()


def test_sort_generates_code():
    result = _run("sort by Revenue")
    assert result["formula"] is None
    assert result["transform_code"] is not None
    assert "sort_values" in result["transform_code"]
    assert not result["requires_sandbox"]


def test_unknown_instruction_returns_error():
    result = _run("do something weird")
    # Should return gracefully with an error message, not raise
    assert "explanation" in result
    # formula_gen_error may be set
    assert result.get("formula_gen_error") is not None or result.get("explanation")


def test_partial_column_match():
    """Column matching should be case-insensitive and partial."""
    result = _run("sum rev")  # 'rev' should match 'Revenue'
    assert result["formula"] is not None
    assert "Revenue" in result["formula"] or "REV" in result["formula"].upper()
