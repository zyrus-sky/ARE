"""Report templates (implementation_plan.md §20): Jinja2 in a sandboxed environment, never raw eval.

Templates write Markdown. Two kinds are listed:
- built in (`services/reports/templates/*.md.j2`, the first line `{# label: ... #}` names it);
- the `report_templates` of installed plugins (`plugins/<id>/plugin.json`), whose files may use the v2 placeholders
  `report_title`, `generated_date`, `executive_summary`, `methodology`, `findings_table`, `source_citations`,
  `appendix_sources` and `risk_overlay_image` (ARE_architecture.md §4F). `pipeline_report` fills all of them.

Every value placed in a template is already Markdown: text from the user's data goes through `md` first.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jinja2 import TemplateError
from jinja2.sandbox import SandboxedEnvironment

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
BUILTIN_DIR = Path(__file__).resolve().parent / "templates"
PLUGINS_DIR = _PROJECT_ROOT / "plugins"
LEGACY_SECTIONS = ("executive_summary", "methodology", "findings_table", "source_citations", "appendix_sources",
                   "risk_overlay_image")
MAX_TEMPLATE_BYTES = 200_000


class ReportTemplateError(ValueError):
    pass


@dataclass
class Template:
    id: str                       # "builtin:<name>" or "plugin:<plugin id>:<template id>"
    label: str
    source: str                   # "Built in" or the plugin's name
    path: Path
    sections: list[str] = field(default_factory=list)

    def public(self) -> dict[str, Any]:
        return {"id": self.id, "label": self.label, "source": self.source, "sections": self.sections}


_MD_SPECIAL = re.compile(r"([\\`*\[\]<>|#])")
_MD_EDGE_UNDERSCORE = re.compile(r"(?<![A-Za-z0-9])_|_(?![A-Za-z0-9])")    # snake_case is never emphasis


def md(value: Any) -> str:
    """Text from data or the user, safe inside Markdown: one line, special characters escaped."""
    if value is None:
        return ""
    return _MD_EDGE_UNDERSCORE.sub(r"\\_", _MD_SPECIAL.sub(r"\\\1", " ".join(str(value).split())))


def md_table(columns: list[str], rows: list[list[Any]]) -> str:
    if not columns:
        return ""
    head = "| " + " | ".join(md(c) for c in columns) + " |"
    rule = "| " + " | ".join("---" for _ in columns) + " |"
    body = ["| " + " | ".join(md(_fmt(v)) for v in r) + " |" for r in rows]
    return "\n".join([head, rule, *body])


def _fmt(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        return f"{v:.6g}"
    return str(v)


def _environment() -> SandboxedEnvironment:
    env = SandboxedEnvironment(autoescape=False, lstrip_blocks=True, keep_trailing_newline=True)   # blank lines are collapsed after
    env.filters["md"] = md
    env.globals["md_table"] = md_table
    return env


def render(template_text: str, context: dict[str, Any]) -> str:
    try:
        out = _environment().from_string(template_text).render(**context)
    except TemplateError as e:
        raise ReportTemplateError(f"the template could not be rendered: {e}") from e
    return re.sub(r"\n{3,}", "\n\n", out).strip() + "\n"


# ─── listing ───

def _builtin() -> list[Template]:
    out = []
    for f in sorted(BUILTIN_DIR.glob("*.md.j2")):
        first = f.read_text(encoding="utf-8").splitlines()[0] if f.stat().st_size else ""
        m = re.match(r"\{#\s*label:\s*(.+?)\s*#\}", first)
        out.append(Template(f"builtin:{f.name[:-6]}", m.group(1) if m else f.name[:-6], "Built in", f))
    return out


def _plugins(root: Path) -> list[Template]:
    out = []
    if not root.is_dir():
        return out
    for pdir in sorted(p for p in root.iterdir() if p.is_dir()):
        try:
            manifest = json.loads((pdir / "plugin.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for t in manifest.get("report_templates") or []:
            if not isinstance(t, dict) or not t.get("id") or not t.get("file"):
                continue
            f = (pdir / str(t["file"])).resolve()
            if pdir.resolve() not in f.parents or not f.is_file():      # never outside the plugin's folder
                continue
            out.append(Template(f"plugin:{pdir.name}:{t['id']}", str(t.get("label") or t["id"]),
                                str(manifest.get("name") or pdir.name), f, [str(s) for s in t.get("sections") or []]))
    return out


def list_templates(plugins_dir: Path = PLUGINS_DIR) -> list[Template]:
    return _builtin() + _plugins(plugins_dir)


def get_template(template_id: str, plugins_dir: Path = PLUGINS_DIR) -> Template:
    for t in list_templates(plugins_dir):
        if t.id == template_id:
            if t.path.stat().st_size > MAX_TEMPLATE_BYTES:
                raise ReportTemplateError("the template file is too large")
            return t
    raise ReportTemplateError(f"no report template {template_id!r}")


# ─── the v2 interface ───

class ReportGenerator:
    """The v2 call (ARE_architecture.md §4F): a template filled from a list of canvas items and knowledge-bank
    references. Nothing is added that the caller did not give: no fixed title or methodology text."""

    def render_report(self, template_content: str, canvas_nodes: list[dict[str, Any]],
                      knowledge_bank_refs: list[dict[str, Any]] | None = None, report_title: str | None = None) -> dict[str, Any]:
        import datetime

        from services.reports.citation_tracker import CitationTracker
        tracker = CitationTracker()
        for n in canvas_nodes:
            tracker.add_citation(str(n.get("id", "")), "canvas_node", md(n.get("label", "")), md(n.get("sublabel", "")),
                                 "Findings")
        refs = []
        for r in knowledge_bank_refs or []:
            k = tracker.add_citation(str(r.get("id", "")), "knowledge_bank", md(r.get("title", "")), md(r.get("description", "")),
                                     "Methodology")
            refs.append(f"- {md(r.get('title', ''))} [{k}]" + (f": {md(r['description'])}" if r.get("description") else ""))
        context = {
            "report_title": md(report_title or "Report"),
            "generated_date": datetime.date.today().strftime("%d %B %Y"),
            "executive_summary": "\n".join(f"- **{md(n.get('label', ''))}** ({md(n.get('type', ''))}): {md(n.get('sublabel', ''))}"
                                           for n in canvas_nodes) or "*No items were given.*",
            "methodology": "\n".join(refs) or "*No method references were given.*",
            "findings_table": md_table(["Item", "Type", "Details"],
                                       [[n.get("label", ""), n.get("type", ""), n.get("sublabel", "")] for n in canvas_nodes]),
            "source_citations": "\n".join(f"- [{c.index}] {c.label}: {c.provenance_details}" for c in tracker.entries)
                                or "*No sources were cited.*",
        }
        context["appendix_sources"] = context["source_citations"]
        return {"markdown": render(template_content, context), "citations_count": len(tracker.entries),
                "generated_at": datetime.datetime.now().isoformat()}

    def export_to_html(self, markdown_text: str) -> str:
        import tempfile

        from services.reports.export import to_html
        title = next((line[2:].strip() for line in markdown_text.splitlines() if line.startswith("# ")), "Report")
        with tempfile.TemporaryDirectory() as empty:          # no local images: the v2 call gives none
            return to_html(markdown_text, Path(empty), title)
