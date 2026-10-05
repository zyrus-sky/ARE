"""A report of a dashboard (implementation_plan.md §21.2): each widget in reading order, its chart drawn with matplotlib
from the widget's own rows, the first rows as a table, and the filters in force (the board's own and any cross-filters
picked on its charts). Text widgets keep their notes. Nothing is written by a model.
"""

from __future__ import annotations

import datetime
import shutil
from pathlib import Path
from typing import Any

from services.common.are_types import DashboardSpec, Filter
from services.reports.pipeline_report import TABLE_ROWS, ReportError, _Results
from services.reports.render import _fmt, md, md_table

OPS = {"eq": "=", "ne": "≠", "gt": ">", "ge": "≥", "lt": "<", "le": "≤", "contains": "contains", "starts_with": "starts with",
       "in": "is", "not_in": "is not", "between": "between", "is_null": "is empty", "not_null": "is not empty"}


def filter_text(f: Filter) -> str:
    op, v = f.op, f.value
    if op in ("is_null", "not_null"):
        return f"{f.field} {OPS[op]}"
    if op == "between" and isinstance(v, (list, tuple)) and len(v) == 2:
        return f"{f.field} between {_fmt(v[0])} and {_fmt(v[1])}"
    if isinstance(v, (list, tuple)):
        shown = ", ".join(_fmt(x) for x in list(v)[:8]) + (f" and {len(v) - 8} more" if len(v) > 8 else "")
        return f"{f.field} {OPS.get(op, op)} {shown}"
    return f"{f.field} {OPS.get(op, op)} {_fmt(v)}"


def _note(text: str) -> str:
    """A text widget's notes, with its headings demoted below the report's own."""
    out = []
    for line in (text or "").splitlines():
        hashes = len(line) - len(line.lstrip("#"))
        out.append("#" * min(6, hashes + 3) + line[hashes:] if hashes and line[hashes:hashes + 1] == " " else line)
    return "\n".join(out).strip()


def build(dash: DashboardSpec, filters: list[Filter], folder: Path, *, title: str) -> tuple[str, dict[str, Any]]:
    """The report's Markdown (charts drawn into ``folder/charts``) and what the report's meta records."""
    from services.data.api import get_catalog
    from services.data.sheets import SheetError, run_sheet
    from services.data.workbook_api import get_store
    from services.data import query

    widgets = sorted(dash.widgets, key=lambda w: (w.y, w.x))
    if not widgets:
        raise ReportError("the dashboard has no widgets")
    folder.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(folder / "charts", ignore_errors=True)
    res, cat, store = _Results(folder), get_catalog(), get_store()
    sections, warnings, used = [], [], {}
    for w in widgets:
        if w.kind == "text":
            if (w.text or "").strip():
                sections.append(([f"### {md(w.title)}"] if w.title else []) + [_note(w.text or "")])
            continue
        sheet = store.get_sheet(w.sheet_id or "")
        name = w.title or (sheet.name if sheet else "Sheet")
        head = [f"### {md(name)}"]
        info = cat.get(sheet.dataset_id) if sheet else None
        if not sheet or not info:
            warnings.append(f"“{name}”: its {'sheet' if not sheet else 'dataset'} no longer exists.")
            sections.append(head + ["*Left out: its " + ("sheet" if not sheet else "dataset") + " no longer exists.*"])
            continue
        used[info.id] = info
        fields = {c.name for c in info.columns} | {c.name for c in sheet.calculated}
        applied = [f for f in filters if f.field in fields]
        try:
            result = run_sheet(sheet, info, cat.parquet_path(info.id), filters)
        except (SheetError, query.QueryError) as e:
            warnings.append(f"“{name}” could not run: {e}")
            sections.append(head + [f"*Could not run: {md(str(e))}*"])
            continue
        value = {**result.model_dump(), "title": name}
        rows, cols = result.result.rows, [c.name for c in result.result.columns]
        about = f"From **{md(info.name)}**" + (f", filtered by {md('; '.join(filter_text(f) for f in applied))}" if applied else "") + "."
        blocks = res.chart(value)
        if result.mark not in ("table", "kpi") and rows:
            blocks.append(md_table(cols, [[r.get(c) for c in cols] for r in rows[:TABLE_ROWS]]))
            if len(rows) > TABLE_ROWS:
                blocks.append(f"*The first {TABLE_ROWS} of {len(rows):,} rows.*")
        if not rows:
            blocks = ["*No rows match the filters.*"]
        sections.append(head + [about] + blocks)

    when = datetime.datetime.now()
    lines = [f"# {md(title)}", "", f"{when.strftime('%d %B %Y, %H:%M')} · dashboard “{md(dash.name)}”", ""]
    if dash.description:
        lines += [md(dash.description), ""]
    lines += ["## Filters in force", ""]
    lines += [f"- {md(filter_text(f))}" for f in filters] or ["- None: every widget shows all its rows."]
    lines += ["", "## Data", ""]
    lines += [f"- **{md(i.name)}**: {i.row_count:,} rows, {len(i.columns)} columns." for i in used.values()] \
        or ["- No widget reads a dataset."]
    lines += ["", "## Widgets", ""]
    for s in sections:
        lines += [part for b in s for part in (b, "")]
    lines += ["---", "", "*Made by ARE from the dashboard's saved sheets, run with the filters above. Charts are drawn from "
              "each widget's own rows; tables show their first rows.*", ""]
    return "\n".join(lines), {"charts": res.charts, "warnings": warnings, "citations": len(used)}
