"""ARE Report Generator Service.

Implements Task 6.3 per ARE_build_tasklist.md and ARE_architecture_v2.md §4F:
Renders reports from Jinja2 templates using a sandboxed environment (never raw eval).
Tracks provenance via CitationTracker and exports to Markdown and HTML.
"""

from __future__ import annotations
import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from jinja2.sandbox import SandboxedEnvironment
from .citation_tracker import CitationTracker


class ReportGenerator:
    """Renders research reports from canvas state and plugin templates."""

    def __init__(self):
        # Sandboxed Jinja2 environment restricts unsafe attribute access and code execution
        self.env = SandboxedEnvironment(autoescape=False)

    def render_report(
        self,
        template_content: str,
        canvas_nodes: list[dict[str, Any]],
        knowledge_bank_refs: Optional[list[dict[str, Any]]] = None,
        report_title: Optional[str] = None,
    ) -> dict[str, Any]:
        """Renders report content with full citation provenance tracking."""
        tracker = CitationTracker()
        knowledge_bank_refs = knowledge_bank_refs or []

        # 1. Register citations for all selected canvas nodes
        for node in canvas_nodes:
            tracker.add_citation(
                source_id=node.get("id", "unknown"),
                source_type="canvas_node",
                label=node.get("label", "Dataset Node"),
                provenance_details=node.get("sublabel", "Active workspace data"),
                section_name="Key Findings & Data Summary",
            )

        # 2. Register citations for surfaced knowledge bank references
        for ref in knowledge_bank_refs:
            tracker.add_citation(
                source_id=ref.get("id", "ref-unknown"),
                source_type="knowledge_bank",
                label=ref.get("title", "Reference Primer"),
                provenance_details=ref.get("description", "Curated sector guideline"),
                section_name="Methodology & Analytical Framework",
            )

        # 3. Synthesize sections from canvas nodes
        exec_summary_lines = []
        findings_table_lines = [
            "| Node ID | Type | Dataset / Asset | Summary / Telemetry | Status |",
            "| :--- | :--- | :--- | :--- | :--- |",
        ]

        for node in canvas_nodes:
            n_id = node.get("id", "")
            n_type = node.get("type", "dataset")
            n_label = node.get("label", "")
            n_sub = node.get("sublabel", "No telemetry")
            n_status = "Skipped" if node.get("skipped") else "Embedded"

            exec_summary_lines.append(f"- **{n_label}** ({n_type.upper()}): {n_sub}")
            findings_table_lines.append(f"| `{n_id}` | `{n_type}` | {n_label} | {n_sub} | **{n_status}** |")

        context = {
            "report_title": report_title or "Environmental Impact Assessment (EIA) Summary Report",
            "generated_date": datetime.date.today().strftime("%B %d, %Y"),
            "executive_summary": "\n".join(exec_summary_lines) if exec_summary_lines else "No active nodes selected.",
            "methodology": (
                "Surface reflectance analysis with normalized difference vegetation index (NDVI) "
                "spectral processing, cross-referenced against EPA buffer guidelines and simulated in E2B sandbox."
            ),
            "findings_table": "\n".join(findings_table_lines),
            "source_citations": tracker.generate_citations_block(),
        }

        # 4. Render template safely
        tmpl = self.env.from_string(template_content)
        rendered_md = tmpl.render(**context)

        return {
            "markdown": rendered_md,
            "citations_count": len(tracker._citations),
            "generated_at": datetime.datetime.now().isoformat(),
        }

    def export_to_html(self, markdown_text: str) -> str:
        """Converts generated Markdown report to standalone styled HTML document."""
        # Simple, clean conversion
        html_body = []
        for line in markdown_text.splitlines():
            if line.startswith("# "):
                html_body.append(f"<h1>{line[2:]}</h1>")
            elif line.startswith("## "):
                html_body.append(f"<h2>{line[3:]}</h2>")
            elif line.startswith("### "):
                html_body.append(f"<h3>{line[4:]}</h3>")
            elif line.startswith("- "):
                html_body.append(f"<li>{line[2:]}</li>")
            elif line.startswith("| "):
                html_body.append(f"<p style='font-family: monospace; font-size: 11px;'>{line}</p>")
            elif line.strip() == "---":
                html_body.append("<hr style='border: 0; border-top: 1px solid #ddd; margin: 20px 0;'/>")
            elif line.strip():
                html_body.append(f"<p>{line}</p>")

        return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8"/>
<title>ARE Research Report</title>
<style>
body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; line-height: 1.6; max-width: 860px; margin: 40px auto; padding: 0 20px; color: #1e293b; }}
h1 {{ color: #0f172a; border-bottom: 2px solid #3b82f6; padding-bottom: 8px; }}
h2 {{ color: #1e293b; margin-top: 28px; }}
code {{ background: #f1f5f9; padding: 2px 5px; border-radius: 4px; font-size: 0.9em; }}
</style>
</head>
<body>
{''.join(html_body)}
</body>
</html>"""
