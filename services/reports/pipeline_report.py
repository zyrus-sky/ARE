"""Reports from a pipeline and its run (implementation_plan.md §20).

What a report holds comes from the run, never from a model:
- **data:** each dataset node's dataset (rows, columns, where it came from, tags);
- **methods:** every node in run order with its settings, how it ran, and for pack tools and paper blocks their
  trust level and references;
- **paper blocks:** for each block, the repository and its full commit, the image, the adapter, the last check, the
  weight files with their SHA-256 fingerprints and the licences, so a reader can tell exactly what ran;
- **results:** the outputs of the result nodes (the Ask answer nodes, or the pipeline's last nodes): tables (first
  rows), charts (drawn with matplotlib from the chart's own rows), text, models and files;
- **sources:** the citation tracker numbers every dataset, referenced method and result, and each section cites them.
The one exception is an optional summary, such as an Ask answer, which is labelled as written by the agent.

The run is the one the caller names (the Canvas's last run, an Ask session's run). Without one the pipeline is run
now, from the node cache where possible, and the report says so.
"""

from __future__ import annotations

import copy
import datetime
import json
import re
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from services.flow import engine
from services.flow.core import REGISTRY, Artifact
from services.reports import charts, export
from services.reports.citation_tracker import CitationTracker
from services.reports.render import PLUGINS_DIR, _fmt, get_template, md, md_table, render

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
ROOT = _PROJECT_ROOT / "data" / "reports"
TABLE_ROWS = 15
MAX_TEXT = 6000
_ID = re.compile(r"^[0-9a-f]{12}$")

TRUST_TEXT = {
    "reproduced": "reproduced the paper's published numbers",
    "tested": "passed its tests",
    "failed": "failed its tests",
    "untested": "not tested",
    "unverified": "not verified",
    "example": "agrees with the repository's own example output or ground truth",     # paper blocks
    "smoke": "ran on a synthetic input and produced valid output",
}
STATUS_TEXT = {
    "done": "Ran", "cached": "Reused a cached result", "error": "Failed", "skipped": "Skipped: an upstream step failed",
    "cancelled": "Cancelled", "running": "Still running", "pending": "Not run",
}


class ReportError(ValueError):
    pass


def _code(v: Any) -> str:
    return "`" + " ".join(str(v).split()).replace("`", "'")[:160] + "`"


def _duration(ms: float | None) -> str:
    if ms is None:
        return ""
    return f"{ms:.0f} ms" if ms < 1000 else f"{ms / 1000:.1f} s"


# ─── pieces ───

def _dataset_info(dataset_id: str | None):
    if not dataset_id:
        return None
    from services.data.api import get_catalog
    return get_catalog().get(dataset_id)


def _setting(param, value: Any) -> str | None:
    """A node setting as Markdown, or None to leave it out."""
    if value is None or value == "" or value == [] or value == {}:
        return None
    t = param.type
    if t == "code":
        return None                                 # shown in the appendix
    if t == "boolean":
        return "yes" if value else "no"
    if t in ("column", "expression"):
        return _code(value)
    if t == "columns":
        return ", ".join(_code(v) for v in value) if isinstance(value, list) else _code(value)
    if t == "dataset":
        info = _dataset_info(str(value))
        return md(info.name) if info else _code(value)
    if t == "aggregations" and isinstance(value, list) and all(isinstance(a, dict) for a in value):
        return ", ".join(f"{md(a.get('fn') or '')}({_code(a['field']) if a.get('field') else '*'})"
                         + (f" as {_code(a['alias'])}" if a.get("alias") else "") for a in value)
    if t == "conditions" and isinstance(value, list) and all(isinstance(c, dict) and c.get("field") for c in value):
        return "; ".join(f"{_code(c['field'])} {md(c.get('op') or '')} {_code(c.get('value'))}".rstrip() for c in value)
    if t in ("conditions", "aggregations", "mapping", "json"):
        return _code(json.dumps(value, ensure_ascii=False, default=str))
    if t == "select" and param.options:
        for o in param.options:
            if isinstance(o, (list, tuple)) and len(o) == 2 and o[0] == value:
                return md(o[1])
    if t == "text":
        s = str(value)
        return md(s[:300] + ("…" if len(s) > 300 else ""))
    return md(value)


def _references(spec) -> tuple[list[str], str | None]:
    """A pack tool's or paper block's references (Markdown) and trust level."""
    badge = spec.badge or {}
    refs: list[str] = []
    if badge.get("tool"):
        from services.packs.registry import get_registry
        tool = get_registry().tool(badge["tool"])
        if tool:
            refs = [md(r.text) + (f" <{r.url}>" if r.url and r.url.startswith(("http://", "https://")) else "") for r in tool.spec.references]
            if badge.get("from_paper"):
                refs.append("Implemented by ARE from the paper “" + md(badge["from_paper"]) + "”")
    elif badge.get("block_id"):
        from services.blocks.registry import get_registry as blocks
        m = blocks().get(badge["block_id"])
        if m:
            paper = m.source.paper or {}
            repo = m.source.repo or {}
            if paper:
                refs.append(md(paper.get("title") or paper.get("id") or "paper") + (f" <{paper['url']}>" if str(paper.get("url", "")).startswith("http") else ""))
            if repo:
                refs.append("Code: " + md(repo.get("url") or repo.get("name") or "") + (f" at {_code(repo['commit'][:12])}" if repo.get("commit") else ""))
            if m.license.code or m.license.weights:
                refs.append("License: " + md(" / ".join(x for x in (m.license.code, m.license.weights) if x)))
    return refs, badge.get("trust")


def _ancestors(nid: str, edges: list[dict]) -> set[str]:
    out, stack = set(), [nid]
    while stack:
        n = stack.pop()
        for e in edges:
            if e["target"] == n and e["source"] not in out:
                out.add(e["source"])
                stack.append(e["source"])
    return out


def _size(n: str | int | None) -> str:
    try:
        b = float(n or 0)
    except ValueError:
        return ""
    for unit in ("B", "KB", "MB", "GB"):
        if b < 1024 or unit == "GB":
            return f"{b:.0f} {unit}" if unit == "B" else f"{b:.1f} {unit}"
        b /= 1024
    return ""


def _block_detail(spec, label: str, n: int) -> dict[str, Any] | None:
    """What a paper block node ran: code at its commit, image, adapter, last check, weights and licences."""
    block_id = (spec.badge or {}).get("block_id")
    if not block_id:
        return None
    from services.blocks.registry import get_registry as blocks
    reg = blocks()
    m = reg.get(block_id)
    if not m:
        return {"n": n, "label": md(label), "name": md(block_id), "missing": True}
    v = reg.verification(m.id) or {}
    paper, repo, lic = m.source.paper or {}, m.source.repo or {}, m.license
    recorded = v.get("weights") if isinstance(v.get("weights"), list) else (m.source.weights or None)
    weights = [f"{_code(w.get('file') or w.get('uri') or '?')} ({_size(w.get('bytes'))}), SHA-256 {_code(w['sha256'])}"
               if w.get("sha256") else f"{_code(w.get('file') or w.get('uri') or '?')} ({_size(w.get('bytes'))}), not fingerprinted"
               for w in recorded or []]
    if recorded is None:
        weights_note = "not recorded (the block was wrapped before ARE kept weight fingerprints; wrap it again to record them)"
    elif not recorded:
        weights_note = "none: no weight files were downloaded into the image at build time"
    else:
        weights_note = ""
    levels = "; ".join(f"{lv.get('level')} {lv.get('status')}" for lv in v.get("levels") or [] if isinstance(lv, dict))
    licence = "; ".join(x for x in (f"code {md(lic.code)}" if lic.code else "code: not stated",
                                     f"weights {md(lic.weights)}" if lic.weights else "weights: not stated",
                                     "commercial use allowed" if lic.commercial_use else "commercial use not allowed"
                                     if lic.commercial_use is False else "") if x)
    paper_ref = paper.get("arxiv") and f"arXiv:{paper['arxiv']}" or paper.get("doi") and f"doi:{paper['doi']}" or ""
    return {"n": n, "label": md(label), "name": md(m.name), "id": _code(m.id), "missing": False,
            "paper": md(paper.get("title") or "") + (f" ({md(paper_ref)})" if paper_ref else ""),
            "code": md(repo.get("url") or ""), "commit": _code(repo.get("commit") or "unknown"),
            "image": _code(m.runtime.image or "none"), "adapter": _code((m.trust or {}).get("adapter") or v.get("adapter") or "unknown"),
            "trust": TRUST_TEXT.get(str((m.trust or {}).get("level")), str((m.trust or {}).get("level") or "unverified")),
            "checks": md(levels), "verified_at": md(str(v.get("verified_at") or (m.trust or {}).get("verified_at") or "")[:10]),
            "weights": weights, "weights_note": weights_note, "licence": licence}


class _Results:
    """Turns output artifacts into Markdown blocks, drawing charts into the report's folder."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.charts = 0
        self.notes: list[str] = []

    def table(self, art: Artifact) -> list[str]:
        from services.data import engine as data_engine
        con = data_engine.connect()
        try:
            cols, rows = data_engine.fetch_rows(con, f"SELECT * FROM {data_engine.parquet_source(Path(art.path))} LIMIT {TABLE_ROWS}")
        finally:
            con.close()
        names = [c.name for c in cols]
        out = [md_table(names, [[r.get(n) for n in names] for r in rows])]
        total = art.rows or len(rows)
        if total > len(rows):
            out.append(f"*The first {len(rows)} of {total:,} rows.*")
        return out

    def chart(self, value: dict) -> list[str]:
        mark = value.get("mark")
        result = value.get("result") or {}
        rows = result.get("rows") or []
        cols = [c.get("name") for c in result.get("columns") or []]
        title = value.get("title") or ""
        if mark == "kpi":
            return [" · ".join(f"**{md(c)}:** {md(_fmt(rows[0].get(c)))}" for c in cols)] if rows else []
        if mark == "table":
            return [md_table(cols, [[r.get(c) for c in cols] for r in rows[:TABLE_ROWS]])]
        self.charts += 1
        name = f"charts/chart-{self.charts}.png"
        png, notes = charts.draw(value, self.folder / name)
        if not png:
            self.charts -= 1
            return [md_table(cols, [[r.get(c) for c in cols] for r in rows[:TABLE_ROWS]])] if cols else []
        return [f"![{md(title or 'chart')}]({name})"] + [f"*{md(n)}*" for n in notes + list(value.get("notes") or [])]

    def blocks(self, art: Artifact) -> list[str]:
        k, v = art.kind, art.value
        if k == "table" and art.path:
            return self.table(art)
        if k == "chart" and isinstance(v, dict):
            return self.chart(v)
        if k == "report" and isinstance(v, dict):
            out: list[str] = []
            for b in v.get("blocks") or []:
                if b.get("type") == "heading":
                    out.append("#### " + md(b.get("text")))
                elif b.get("type") == "text":
                    out.append(str(b.get("text") or "")[:MAX_TEXT])
                elif b.get("type") == "table":
                    out.append(md_table(b.get("columns") or [], (b.get("rows") or [])[:TABLE_ROWS]))
                elif b.get("type") == "chart":
                    out += self.chart(b.get("chart") or {})
            return out
        if k == "text":
            s = str(v or "")
            return [s[:MAX_TEXT] + ("…" if len(s) > MAX_TEXT else "")]
        if k == "json":
            return ["```json\n" + json.dumps(v, indent=2, default=str)[:3000] + "\n```"]
        if k == "model" and isinstance(v, dict):
            return ["\n".join(f"- **{md(key)}:** {md(val if not isinstance(val, (dict, list)) else json.dumps(val, default=str)[:200])}"
                              for key, val in list(v.items())[:20])]
        if k == "files" and isinstance(v, dict):
            names = ", ".join(_code(n) for n in (v.get("files") or [])[:10])
            return [f"{v.get('count', 0)} files, {(v.get('bytes') or 0) / 1e6:.1f} MB" + (f" ({md(v['data_type'])})" if v.get("data_type") else "")
                    + (f": {names}" + ("…" if (v.get("count") or 0) > 10 else "") if names else "")]
        return [f"*({md(k)} output)*"]


# ─── the report ───

def _resolve_states(graph: dict, run_id: str | None, states: dict | None) -> tuple[dict, str | None, bool]:
    if states is not None:
        return states, run_id, False
    run = engine.get_run(run_id) if run_id else None
    if run and run.status != "running":
        return run.to_dict()["states"], run.id, False
    run = engine.register(copy.deepcopy(graph), source="report")
    engine.execute(run)
    return run.to_dict()["states"], run.id, True


def build_context(graph: dict, folder: Path, *, title: str, states: dict | None = None, run_id: str | None = None,
                  summary: str = "", caveats: list[str] | None = None, answer_nodes: list[str] | None = None,
                  question: str = "", pipeline: str = "") -> dict[str, Any]:
    try:
        nodes, edges = engine.parse(copy.deepcopy(graph))
        seq = engine.order(nodes, edges)
    except engine.GraphError as e:
        raise ReportError(str(e)) from e
    if not seq:
        raise ReportError("the pipeline is empty")
    states, run_id, ran_now = _resolve_states(graph, run_id, states)
    tracker = CitationTracker()
    label = {nid: str((nodes[nid].get("data") or {}).get("label") or REGISTRY[nodes[nid]["type"]].label) for nid in seq}
    number = {nid: k + 1 for k, nid in enumerate(seq)}

    datasets, dataset_cite = [], {}
    for nid in seq:
        if nodes[nid]["type"] != "dataset_source":
            continue
        info = _dataset_info(((nodes[nid].get("data") or {}).get("params") or {}).get("dataset"))
        if not info:
            continue
        src = info.source
        origin = (f"from {src.url}" if src.url else f"file {Path(src.path).name}" if src.path else
                  f"table {src.table}" if src.table else f"{info.kind} dataset")
        details = f"{info.row_count:,} rows, {len(info.columns)} columns; {origin}; added {info.created_at[:10]}"
        dataset_cite[nid] = tracker.add_citation(nid, "dataset", info.name, details, "Data")
        datasets.append({"name": md(info.name), "rows": f"{info.row_count:,}", "columns": len(info.columns),
                         "source": md(origin[0].upper() + origin[1:]) + ".", "tags": md(", ".join(info.tags)),
                         "description": md(info.description), "cite": dataset_cite[nid]})

    steps, code, blocks = [], [], []
    for nid in seq:
        node, spec = nodes[nid], REGISTRY[nodes[nid]["type"]]
        params = engine._params(node)                # the settings the node ran with, defaults included
        st = states.get(nid) or {}
        status = st.get("status") or "pending"
        settings = []
        for p in spec.params:
            text = _setting(p, params.get(p.key))
            if text:
                settings.append({"label": md(p.label), "value": text})
            if p.type == "code" and str(params.get(p.key) or "").strip():
                lang = "sql" if "sql" in spec.id else "r" if spec.id.endswith("_r") else "python"
                code.append({"n": number[nid], "label": md(label[nid]), "lang": lang, "text": str(params[p.key]).strip()})
        refs, trust = _references(spec)
        if (detail := _block_detail(spec, label[nid], number[nid])) is not None:
            blocks.append(detail)
        cite = tracker.add_citation(nid, "method", label[nid], "; ".join(refs), "Methods") if refs else None
        status_text = STATUS_TEXT.get(status, status)
        if status == "done" and st.get("duration_ms") is not None:
            status_text += f" in {_duration(st['duration_ms'])}"
        if status == "error" and st.get("error"):
            status_text += ": " + md(st["error"][:300])
        steps.append({"n": number[nid], "label": md(label[nid]), "kind": md(spec.label) if spec.label != label[nid] else "",
                      "category": md(spec.category),
                      "status": status, "status_text": status_text + ".", "settings": settings,
                      "settings_text": "; ".join(f"{s['label']}: {s['value']}" for s in settings),
                      "inputs": [md(label[e["source"]]) for e in edges if e["target"] == nid],
                      "trust": trust, "trust_text": TRUST_TEXT.get(trust or "", trust or ""),
                      "references": refs, "cite": cite})

    folder.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(folder / "charts", ignore_errors=True)
    res = _Results(folder)
    targets = [n for n in (answer_nodes or []) if n in nodes] or [n for n in seq if not any(e["source"] == n for e in edges)]
    results, warnings = [], []
    cited_steps = {s_nid for s_nid, s in zip(seq, steps) if s["cite"]}
    for nid in [n for n in seq if n in targets]:
        spec, st = REGISTRY[nodes[nid]["type"]], states.get(nid) or {}
        # a result cites the datasets it came from and the referenced methods that made it
        cites = sorted({tracker.add_citation(a, "", "", "", "Results") for a in _ancestors(nid, edges) | {nid}
                        if a in dataset_cite or a in cited_steps})
        entry = {"label": md(label[nid]), "step": number[nid], "cites": cites, "blocks": [], "note": ""}
        if st.get("status") not in ("done", "cached") or not st.get("key"):
            entry["note"] = f"No result: {STATUS_TEXT.get(st.get('status') or 'pending', 'not run').lower()}."
            warnings.append(f"Step {number[nid]} ({label[nid]}) has no result.")
        else:
            for port in spec.outputs:
                try:
                    art = engine.load_output(st["key"], port.id)
                except KeyError:
                    entry["note"] = "Its output is no longer in the cache; run the pipeline again."
                    warnings.append(f"Step {number[nid]} ({label[nid]}): output no longer cached.")
                    continue
                if len(spec.outputs) > 1:
                    entry["blocks"].append(f"**{md(port.label)}**")
                entry["blocks"] += res.blocks(art)
        results.append(entry)

    citations = [{"index": c.index, "kind": c.source_type, "label": md(c.label), "details": md(c.provenance_details),
                  "sections": ", ".join(c.linked_sections)} for c in tracker.entries]
    when = datetime.datetime.now()
    ctx: dict[str, Any] = {
        "title": md(title), "report_title": md(title), "generated": when.strftime("%d %B %Y, %H:%M"),
        "generated_date": when.strftime("%d %B %Y"), "pipeline": md(pipeline), "question": md(question),
        "summary": (summary or "").strip()[:MAX_TEXT], "caveats": [md(c) for c in caveats or []],
        "datasets": datasets, "steps": steps, "results": results, "citations": citations, "code": code, "blocks": blocks,
        "run_id": run_id or "", "ran_now": ran_now, "warnings": warnings, "charts": res.charts,
    }
    ctx.update(_legacy(ctx))
    return ctx


def _cites(ns: list[int]) -> str:
    return f" [{', '.join(map(str, ns))}]" if ns else ""


def _legacy(ctx: dict) -> dict[str, str]:
    """The v2 placeholders (ARE_architecture.md §4F), so plugin templates keep working."""
    steps, results, datasets = ctx["steps"], ctx["results"], ctx["datasets"]
    overview = (f"This report covers {len(datasets)} dataset{'s' * (len(datasets) != 1)}, {len(steps)} "
                f"step{'s' * (len(steps) != 1)} and {len(results)} result{'s' * (len(results) != 1)}.")
    summary = ctx["summary"] + ("\n\n" + "\n".join(f"- {c}" for c in ctx["caveats"]) if ctx["caveats"] else "")
    methodology = "\n".join(f"{s['n']}. **{s['label']}**{' (' + s['kind'] + ')' if s['kind'] else ''}{_cites([s['cite']] if s['cite'] else [])}. "
                            f"{s['settings_text'] + '. ' if s['settings_text'] else ''}{s['status_text']}"
                            + (f" Trust: {s['trust_text']}." if s["trust"] else "") for s in steps)
    findings = md_table(["Result", "Step", "What it holds", "Sources"],
                        [[r["label"], r["step"], r["note"] or f"{len(r['blocks'])} part{'s' * (len(r['blocks']) != 1)}",
                          ", ".join(map(str, r["cites"]))] for r in results])
    citations = "\n".join(f"- [{c['index']}] {c['label']}: {c['details']} (cited in {c['sections']})" for c in ctx["citations"]) \
        or "*No sources were cited.*"
    image = next((b for r in results for b in r["blocks"] if b.startswith("![")), "")
    return {"executive_summary": (summary + "\n\n" + overview).strip(), "methodology": methodology,
            "findings_table": findings, "source_citations": citations, "appendix_sources": citations,
            "risk_overlay_image": image}


# ─── storage ───

class ReportStore:
    def __init__(self, root: Path = ROOT, plugins_dir: Path = PLUGINS_DIR):
        self.root = root
        self.plugins_dir = plugins_dir
        self._lock = threading.Lock()

    def _dir(self, rid: str) -> Path:
        if not _ID.match(rid):
            raise ReportError("not a report id")
        return self.root / rid

    def create(self, graph: dict, *, title: str, template: str = "builtin:full", source: str = "canvas",
               pipeline_id: str | None = None, **kw: Any) -> dict[str, Any]:
        tmpl = get_template(template, self.plugins_dir)
        rid = uuid.uuid4().hex[:12]
        folder = self._dir(rid)
        try:
            ctx = build_context(graph, folder, title=title.strip() or "Report", **kw)
            text = render(tmpl.path.read_text(encoding="utf-8"), ctx)
        except Exception:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        return self._write(folder, text, {
            "id": rid, "title": title.strip() or "Report", "template": tmpl.id, "template_label": tmpl.label,
            "source": source, "pipeline_id": pipeline_id, "run_id": ctx["run_id"], "ran_now": ctx["ran_now"],
            "charts": ctx["charts"], "citations": len(ctx["citations"]), "warnings": ctx["warnings"],
            "unfilled": [s for s in tmpl.sections if s not in ctx]})

    def create_dashboard(self, dash, filters: list, *, title: str = "") -> dict[str, Any]:
        """A report of a dashboard's widgets with the given filters in force (services/reports/dashboard_report.py)."""
        from services.reports import dashboard_report
        rid = uuid.uuid4().hex[:12]
        folder = self._dir(rid)
        title = title.strip() or dash.name
        try:
            text, info = dashboard_report.build(dash, filters, folder, title=title)
        except Exception:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        return self._write(folder, text, {
            "id": rid, "title": title, "template": "builtin:dashboard", "template_label": "Dashboard report",
            "source": "dashboard", "pipeline_id": None, "dashboard_id": dash.id, "run_id": "", "ran_now": False,
            "charts": info["charts"], "citations": info["citations"], "warnings": info["warnings"], "unfilled": []})

    def _write(self, folder: Path, text: str, meta: dict[str, Any]) -> dict[str, Any]:
        (folder / "report.md").write_text(text, encoding="utf-8")
        meta = {**meta, "created": time.time()}
        (folder / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        return {**meta, "markdown": text}

    def get(self, rid: str) -> dict[str, Any] | None:
        folder = self._dir(rid)
        try:
            meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
            return {**meta, "markdown": (folder / "report.md").read_text(encoding="utf-8")}
        except (OSError, ValueError):
            return None

    def list(self, limit: int = 50) -> list[dict[str, Any]]:
        out = []
        if self.root.is_dir():
            for d in self.root.iterdir():
                try:
                    out.append(json.loads((d / "meta.json").read_text(encoding="utf-8")))
                except (OSError, ValueError):
                    continue
        return sorted(out, key=lambda m: -m.get("created", 0))[:limit]

    def export(self, rid: str, fmt: str) -> tuple[Path, str]:
        """The report as a file: (path, media type). Markdown with charts comes as a .zip with its chart images."""
        rep = self.get(rid)
        if not rep:
            raise ReportError("report not found")
        folder = self._dir(rid)
        with self._lock:
            if fmt == "html":
                f = folder / "report.html"
                f.write_text(export.to_html(rep["markdown"], folder, rep["title"]), encoding="utf-8")
                return f, "text/html"
            if fmt == "docx":
                return export.to_docx(rep["markdown"], folder, folder / "report.docx", rep["title"]), \
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            if fmt == "md":
                if not (folder / "charts").is_dir():
                    return folder / "report.md", "text/markdown"
                import zipfile
                f = folder / "report.zip"
                with zipfile.ZipFile(f, "w", zipfile.ZIP_DEFLATED) as z:
                    z.write(folder / "report.md", "report.md")
                    for png in sorted((folder / "charts").glob("*.png")):
                        z.write(png, f"charts/{png.name}")
                return f, "application/zip"
        raise ReportError(f"unknown format {fmt!r}: md, html or docx")


_store: ReportStore | None = None


def get_store() -> ReportStore:
    global _store
    if _store is None:
        _store = ReportStore()
    return _store
