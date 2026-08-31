"""Unit tests for Phase 5 & 6 — Plugin Schema Validation & Report Generation.

Implements Task 6.5 per ARE_build_tasklist.md:
Verifies plugin.json manifest validation, knowledge-bank indexing rules,
sandboxed report generation, and citation tracking.
"""

import importlib.util
import json
from pathlib import Path

_validator_path = Path("packages/plugin-sdk/validator.py")
_spec = importlib.util.spec_from_file_location("plugin_sdk_validator", _validator_path)
_plugin_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_plugin_mod)

validate_plugin_manifest = _plugin_mod.validate_plugin_manifest
validate_manifest_file = _plugin_mod.validate_manifest_file
from services.reports.render import ReportGenerator
from services.reports.citation_tracker import CitationTracker


def test_valid_eia_manifest():
    manifest_path = Path("plugins/eia-environmental/plugin.json")
    is_valid, errors = validate_manifest_file(manifest_path)
    assert is_valid is True, f"Valid EIA manifest rejected: {errors}"
    assert len(errors) == 0


def test_reject_manifest_missing_required_fields():
    invalid_manifest = {
        "plugin_id": "bad-plugin",
        "name": "Missing Sector and Tools",
        # missing version, sector, ui_components, backend_tools, permissions
    }
    is_valid, errors = validate_plugin_manifest(invalid_manifest)
    assert is_valid is False
    assert any("version" in err for err in errors)
    assert any("sector" in err for err in errors)
    assert any("backend_tools" in err for err in errors)


def test_reject_manifest_invalid_sandbox_tier():
    bad_tier_manifest = {
        "plugin_id": "test-plugin",
        "name": "Test Plugin",
        "version": "1.0.0",
        "sector": "Testing",
        "ui_components": {"left_panel": [], "right_panel": [], "node_types": []},
        "backend_tools": [
            {
                "name": "unsafe_tool",
                "entry": "tool.py:run",
                "sandbox_tier": "root_host_exec",  # Illegal tier!
            }
        ],
        "permissions": {
            "network": [],
            "filesystem": "sandbox-scoped-only",
        },
    }
    is_valid, errors = validate_plugin_manifest(bad_tier_manifest)
    assert is_valid is False
    assert any("sandbox_tier" in err for err in errors)


def test_sandboxed_report_generation_with_citation_tracking():
    gen = ReportGenerator()
    template_path = Path("plugins/eia-environmental/report_templates/eia_summary.md")
    template_content = template_path.read_text(encoding="utf-8")

    canvas_nodes = [
        {
            "id": "node-1",
            "type": "dataset",
            "label": "landsat_ndvi_2026.parquet",
            "sublabel": "42,800 rows • 12 bands",
            "skipped": False,
        },
        {
            "id": "node-2",
            "type": "simulation",
            "label": "canopy_microclimate.R",
            "sublabel": "E2B Sandbox • 3 IQR anomalies",
            "skipped": False,
        },
    ]

    kb_refs = [
        {
            "id": "ref-eia-01",
            "title": "EPA Environmental Impact Guidelines 2026",
            "description": "Standard regulatory thresholds for vegetative canopy disturbance.",
        }
    ]

    result = gen.render_report(
        template_content=template_content,
        canvas_nodes=canvas_nodes,
        knowledge_bank_refs=kb_refs,
        report_title="Deforestation EIA Summary Report",
    )

    md = result["markdown"]
    assert "Deforestation EIA Summary Report" in md
    assert "landsat_ndvi_2026.parquet" in md
    assert "canopy_microclimate.R" in md
    assert "EPA Environmental Impact Guidelines 2026" in md
    assert result["citations_count"] == 3

    # Verify HTML exporter
    html = gen.export_to_html(md)
    assert "<!DOCTYPE html>" in html
    assert "Deforestation EIA Summary Report" in html
