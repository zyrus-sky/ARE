"""Sheets (F2): shelves → QuerySpec, automatic chart choice ("Show Me"), and saved sheets/dashboards.

A sheet is what an analyst builds by dragging fields onto shelves. Fields without an aggregation are
dimensions (grouped by); fields with one are measures. The same translation serves the Authoring page,
dashboard widgets and globe layers, so a chart always shows exactly what its query returns.
"""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

from services.common.are_types import (
    Aggregate, DashboardSpec, DatasetInfo, Encoding, Filter, GroupBy, OrderBy, QuerySpec, SheetResult, SheetSpec,
    ShelfField,
)
from services.data import engine, query
from services.data.catalog import new_id, now

AGG_LABEL = {"count": "COUNT", "count_distinct": "COUNTD", "sum": "SUM", "avg": "AVG", "min": "MIN", "max": "MAX",
             "median": "MEDIAN", "stddev": "STDEV", "var": "VAR", "p25": "P25", "p75": "P75"}
RECORDS = "Number of records"
MAP_LIMIT = 20_000
HISTOGRAM_BINS = 20
BOX_STATS = ("min", "p25", "median", "p75", "max")
MAX_CELLS = 2_500                     # heatmap: categories across × down
_NUMERIC = ("TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT", "UTINYINT", "USMALLINT", "UINTEGER", "UBIGINT",
            "FLOAT", "DOUBLE", "DECIMAL", "REAL")


class SheetError(ValueError):
    pass


def alias(f: ShelfField) -> str:
    if f.agg and f.agg != "none":
        return f"{AGG_LABEL[f.agg]}({f.field})"
    if f.date_part:
        return f"{f.date_part.upper()}({f.field})"
    if f.bin:
        return f"{f.field} (bin {f.bin:g})"
    return f.field


def _is_measure(f: ShelfField) -> bool:
    return f.agg is not None


def _temporal(f: ShelfField, types: dict[str, str]) -> bool:
    t = types.get(f.field, "").upper()
    return bool(f.date_part) or t.startswith(("DATE", "TIMESTAMP", "TIME"))


def _numeric(f: ShelfField, types: dict[str, str]) -> bool:
    return types.get(f.field, "").upper().startswith(_NUMERIC)


def _types(info: DatasetInfo, sheet: SheetSpec) -> dict[str, str]:
    t = {c.name: c.type for c in info.columns}
    for c in sheet.calculated:
        t.setdefault(c.name, "")
    return t


def compile_sheet(sheet: SheetSpec, info: DatasetInfo, extra_filters: list[Filter] | None = None) -> tuple[QuerySpec, Encoding, str, list[str]]:
    """Returns (query, encoding, resolved mark, notes)."""
    types = _types(info, sheet)
    notes: list[str] = []
    for f in [*sheet.columns, *sheet.rows, *(x for x in (sheet.color, sheet.size, sheet.label) if x), *sheet.detail]:
        if f.field not in types:
            raise SheetError(f"unknown field '{f.field}'")
    filters = list(sheet.filters) + [f for f in extra_filters or [] if f.field in types]
    axis = [*sheet.columns, *sheet.rows]
    extras = [f for f in (sheet.color, sheet.size, sheet.label) if f] + list(sheet.detail)
    mark = sheet.mark
    geo = info.geo

    # Map: individual points with their encodings, sampled to a manageable number
    fields_used = {f.field for f in axis + extras}
    if mark == "map" or (mark == "auto" and geo and {geo.lat, geo.lon} <= fields_used):
        if not geo:
            raise SheetError("this dataset has no latitude/longitude columns")
        select = list(dict.fromkeys([geo.lat, geo.lon, *(f.field for f in extras if f)]))
        enc = Encoding(lat=geo.lat, lon=geo.lon, color=sheet.color.field if sheet.color else None,
                       size=sheet.size.field if sheet.size else None, label=sheet.label.field if sheet.label else None)
        q = QuerySpec(dataset_id=info.id, select=select, calculated=sheet.calculated,
                      filters=[*filters, Filter(field=geo.lat, op="not_null"), Filter(field=geo.lon, op="not_null")],
                      limit=min(sheet.limit or MAP_LIMIT, MAP_LIMIT), count_total=True)
        return q, enc, "map", notes

    # Histogram: one numeric field, binned, counted
    if mark == "histogram":
        target = next((f for f in axis if not f.date_part), None)
        if not target:
            raise SheetError("a histogram needs a numeric field on Columns or Rows")
        prof = {p.name: p for p in info.profile or []}.get(target.field)
        width = target.bin
        if not width:
            lo, hi = (prof.min, prof.max) if prof else (None, None)
            try:
                span = float(hi) - float(lo)
            except (TypeError, ValueError):
                raise SheetError(f"'{target.field}' is not numeric") from None
            width = span / HISTOGRAM_BINS if span > 0 else 1.0
        bin_alias = f"{target.field} (bin)"
        q = QuerySpec(dataset_id=info.id, calculated=sheet.calculated, filters=filters,
                      group_by=[GroupBy(field=target.field, bin=width, alias=bin_alias)],
                      aggregates=[Aggregate(fn="count", alias=RECORDS)], limit=10_000)
        return q, Encoding(x=[bin_alias], y=[RECORDS]), "histogram", notes

    # Box plot: the five numbers of one numeric field (min, quartiles, median, max), per category of the first dimension
    if mark == "box":
        target = next((f for f in axis if _is_measure(f) and f.agg != "count"), None) \
            or next((f for f in axis if _numeric(f, types) and not f.date_part), None)
        if not target:
            raise SheetError("a box plot needs a numeric field on Columns or Rows")
        cat = next((f for f in axis if f is not target and not _is_measure(f)), None)
        stats = [ShelfField(field=target.field, agg=fn) for fn in BOX_STATS]
        q = QuerySpec(dataset_id=info.id, calculated=sheet.calculated, filters=filters,
                      group_by=[GroupBy(field=cat.field, date_part=cat.date_part, bin=cat.bin, alias=alias(cat))] if cat else [],
                      aggregates=[Aggregate(fn=s.agg, field=s.field, alias=alias(s)) for s in stats]
                      + [Aggregate(fn="count", field=target.field, alias=RECORDS)],
                      order_by=[OrderBy(field=alias(cat))] if cat else [], limit=sheet.limit or 200, count_total=True)
        if target.agg and target.agg not in ("none", *BOX_STATS):
            notes.append(f"a box plot shows the spread of {target.field} itself, not its {target.agg}")
        return q, Encoding(x=[alias(cat)] if cat else [], y=[alias(s) for s in stats]), "box", notes

    measures = [f for f in axis + extras if _is_measure(f) and f.agg != "none"]
    raw_measures = [f for f in axis + extras if f.agg == "none"]
    dims = [f for f in axis + extras if not _is_measure(f)]

    if not measures and raw_measures and axis and all(f.agg == "none" for f in axis):
        # Disaggregated: every row, e.g. a scatter of two measures, or one line per colour category. Colour, size
        # and label fields come along as plain columns (grouping by them would add a record count to plot).
        select = list(dict.fromkeys(f.field for f in raw_measures + dims))
        order = [sheet.sort] if sheet.sort else []
        if not order and mark in ("line", "area") and sheet.columns:
            order = [OrderBy(field=sheet.columns[0].field)]          # lines are drawn in x order
        q = QuerySpec(dataset_id=info.id, select=select, calculated=sheet.calculated, filters=filters,
                      limit=sheet.limit, order_by=order, count_total=True)
        enc = Encoding(x=[f.field for f in sheet.columns], y=[f.field for f in sheet.rows],
                       color=sheet.color.field if sheet.color else None, size=sheet.size.field if sheet.size else None,
                       label=sheet.label.field if sheet.label else None)
        resolved = mark if mark != "auto" else ("scatter" if enc.x and enc.y else "table")
        return q, enc, resolved, notes

    group_by: list[GroupBy] = []
    seen: set[str] = set()
    for f in dims + raw_measures:   # in an aggregated view, row-level measures act as dimensions
        a = alias(f)
        if a not in seen:
            seen.add(a)
            group_by.append(GroupBy(field=f.field, date_part=f.date_part, bin=f.bin, alias=a))
    aggregates: list[Aggregate] = []
    agg_seen: set[str] = set()
    for f in measures:
        a = alias(f)
        if a not in agg_seen:
            agg_seen.add(a)
            aggregates.append(Aggregate(fn=f.agg, field=f.field, alias=a))
    x = [alias(f) for f in sheet.columns]
    y = [alias(f) for f in sheet.rows]
    if not aggregates:
        # Only dimensions: count records, on the axis that has no fields (horizontal bars when only Rows is used)
        aggregates = [Aggregate(fn="count", alias=RECORDS)]
        if sheet.rows and not sheet.columns:
            x = [*x, RECORDS]
        else:
            y = [*y, RECORDS]
    order = [sheet.sort] if sheet.sort else []
    q = QuerySpec(dataset_id=info.id, calculated=sheet.calculated, filters=filters, group_by=group_by,
                  aggregates=aggregates, order_by=order, limit=sheet.limit, count_total=True)
    enc = Encoding(x=x, y=y, color=alias(sheet.color) if sheet.color else None,
                   size=alias(sheet.size) if sheet.size else None, label=alias(sheet.label) if sheet.label else None)

    if mark == "auto":
        x_meas = any(_is_measure(f) for f in sheet.columns)
        y_meas = any(_is_measure(f) for f in sheet.rows)
        axis_dims = [f for f in axis if not _is_measure(f)]
        if not group_by:
            mark = "kpi"
        elif x_meas and y_meas:
            mark = "scatter"
        elif axis_dims and any(_temporal(f, types) for f in axis_dims):
            mark = "line"
        elif axis_dims:
            mark = "bar"
        else:
            mark = "table"
    if mark == "pie" and (len(group_by) != 1 or len(aggregates) != 1):
        notes.append("a pie needs exactly one dimension and one measure; showing a bar chart")
        mark = "bar"
    if mark == "heatmap":
        # one dimension across (Columns) and one down (Rows); the measure (on Color, or the axes) colours the cells
        across = next((f for f in sheet.columns if not _is_measure(f)), None)
        down = next((f for f in sheet.rows if not _is_measure(f)), None)
        if not (across and down):
            raise SheetError("a heatmap needs a dimension on Columns and another on Rows")
        value = alias(sheet.color) if sheet.color and _is_measure(sheet.color) else \
            next((a.alias for a in aggregates), RECORDS)
        enc = Encoding(x=[alias(across)], y=[alias(down)], color=value, label=enc.label)
        q = q.model_copy(update={"limit": min(sheet.limit or MAX_CELLS, MAX_CELLS)})
    return q, enc, mark, notes


def run_sheet(sheet: SheetSpec, info: DatasetInfo, parquet: Path, extra_filters: list[Filter] | None = None) -> SheetResult:
    q, enc, mark, notes = compile_sheet(sheet, info, extra_filters)
    result = query.run_query(q, info, parquet)
    if result.truncated:
        notes.append(f"showing {len(result.rows):,} of {result.total:,} rows" if result.total else "result truncated")
    coarse = next((f for f in sheet.columns if f.date_part in ("week", "month", "quarter", "year")), None)
    if coarse and len(result.rows) == 1 and mark in ("line", "area", "bar"):
        notes.append(f"every row falls in one {coarse.date_part}; group '{coarse.field}' by day to see a trend")
    return SheetResult(mark=mark, encoding=enc, result=result, notes=notes)


# ─── storage ──────────────────────────────────────────────────────────────────

class WorkbookStore:
    """Saved sheets and dashboards, in the catalog's SQLite file."""

    def __init__(self, db: Path):
        self._db = db
        self._lock = threading.Lock()
        with self._conn() as c:
            c.execute("CREATE TABLE IF NOT EXISTS sheets (id TEXT PRIMARY KEY, dataset_id TEXT, updated_at TEXT, spec TEXT)")
            c.execute("CREATE TABLE IF NOT EXISTS dashboards (id TEXT PRIMARY KEY, updated_at TEXT, spec TEXT)")

    def _conn(self) -> sqlite3.Connection:
        return sqlite3.connect(self._db, timeout=30)

    def save_sheet(self, sheet: SheetSpec) -> SheetSpec:
        sheet = sheet.model_copy(update={"id": sheet.id or new_id(), "created_at": sheet.created_at or now(), "updated_at": now()})
        if not sheet.id.isalnum():
            raise SheetError("invalid sheet id")
        with self._lock, self._conn() as c:
            c.execute("INSERT OR REPLACE INTO sheets VALUES (?, ?, ?, ?)",
                      (sheet.id, sheet.dataset_id, sheet.updated_at, sheet.model_dump_json()))
        return sheet

    def get_sheet(self, sheet_id: str) -> SheetSpec | None:
        with self._conn() as c:
            row = c.execute("SELECT spec FROM sheets WHERE id = ?", (sheet_id,)).fetchone()
        return SheetSpec.model_validate_json(row[0]) if row else None

    def list_sheets(self, dataset_id: str | None = None) -> list[SheetSpec]:
        with self._conn() as c:
            rows = c.execute("SELECT spec FROM sheets " + ("WHERE dataset_id = ? " if dataset_id else "")
                             + "ORDER BY updated_at DESC", (dataset_id,) if dataset_id else ()).fetchall()
        return [SheetSpec.model_validate_json(r[0]) for r in rows]

    def delete_sheet(self, sheet_id: str) -> bool:
        with self._lock, self._conn() as c:
            n = c.execute("DELETE FROM sheets WHERE id = ?", (sheet_id,)).rowcount
        return n > 0

    def save_dashboard(self, dash: DashboardSpec) -> DashboardSpec:
        dash = dash.model_copy(update={"id": dash.id or new_id(), "created_at": dash.created_at or now(), "updated_at": now()})
        if not dash.id.isalnum():
            raise SheetError("invalid dashboard id")
        with self._lock, self._conn() as c:
            c.execute("INSERT OR REPLACE INTO dashboards VALUES (?, ?, ?)", (dash.id, dash.updated_at, dash.model_dump_json()))
        return dash

    def get_dashboard(self, dash_id: str) -> DashboardSpec | None:
        with self._conn() as c:
            row = c.execute("SELECT spec FROM dashboards WHERE id = ?", (dash_id,)).fetchone()
        return DashboardSpec.model_validate_json(row[0]) if row else None

    def list_dashboards(self) -> list[DashboardSpec]:
        with self._conn() as c:
            rows = c.execute("SELECT spec FROM dashboards ORDER BY updated_at DESC").fetchall()
        return [DashboardSpec.model_validate_json(r[0]) for r in rows]

    def delete_dashboard(self, dash_id: str) -> bool:
        with self._lock, self._conn() as c:
            n = c.execute("DELETE FROM dashboards WHERE id = ?", (dash_id,)).rowcount
        return n > 0


_ADDITIVE = ("count", "qty", "quantity", "amount", "volume", "sales", "revenue", "total", "sum", "num_", "n_", "cases",
             "deaths", "population", "area", "loss", "spend", "cost", "units", "orders", "views", "shares")


def default_agg(name: str) -> str:
    """Sum quantities that add up (counts, amounts); average levels and rates (prices, scores, percentages)."""
    n = name.lower()
    return "sum" if any(k in n for k in _ADDITIVE) and not any(k in n for k in ("pct", "percent", "rate", "ratio", "avg", "mean")) else "avg"


def _date_part_for(prof) -> str:
    """Grouping that gives a readable number of points for the column's actual date range."""
    from datetime import datetime
    try:
        lo, hi = (datetime.fromisoformat(str(v)[:19]) for v in (prof.min, prof.max))
    except (TypeError, ValueError, AttributeError):
        return "month"
    days = (hi - lo).days
    return "day" if days <= 90 else "week" if days <= 365 else "month" if days <= 365 * 5 else "year"


def suggest_sheet(info: DatasetInfo) -> SheetSpec:
    """A sensible first chart for a dataset: its first text/date dimension against its first measure."""
    dims = [c for c in info.columns if c.role == "dimension"]
    meas = [c for c in info.columns if c.role == "measure" and (not info.geo or c.name not in (info.geo.lat, info.geo.lon))]
    temporal = next((c for c in dims if c.type.upper().startswith(("DATE", "TIMESTAMP"))), None)
    prof = {p.name: p for p in info.profile or []}
    low_card = next((c for c in dims if c is not temporal and (prof.get(c.name) and (prof[c.name].distinct or 0) <= 50)), None)
    x = temporal or low_card or (dims[0] if dims else None)
    cols = [ShelfField(field=x.name, date_part=_date_part_for(prof.get(x.name)) if x is temporal else None)] if x else []
    rows = [ShelfField(field=meas[0].name, agg=default_agg(meas[0].name))] if meas else []
    return SheetSpec(name=f"{info.name} overview", dataset_id=info.id, columns=cols, rows=rows,
                     sort=OrderBy(field=alias(rows[0]), desc=True) if rows and x and x is not temporal else None)
