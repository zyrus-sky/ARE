"""Formula generation LangGraph node and FastAPI endpoint.

Pillar C — Smart Data Grid: translates plain-English instructions into
Univer-compatible spreadsheet formulas or Pandas/DuckDB snippets.

The LangGraph node uses the same `get_llm()` factory as the main
orchestrator, so it inherits the configured model automatically.
"""
