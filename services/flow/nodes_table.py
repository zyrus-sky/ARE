"""Data in/out and table transforms. Each transform is one SQL statement over its input(s), so the run and the
exported script execute the same query."""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any

from services.common.are_types import DatasetSource
from services.data import ingest
from services.data.catalog import new_id
from services.data.expr import ExprError, compile_expr, quote_ident as qi, quote_str
from services.flow.core import Artifact, Ctx, NodeError, Param, Port, node

TYPES = {"integer": "BIGINT", "number": "DOUBLE", "text": "VARCHAR", "date": "DATE", "timestamp": "TIMESTAMP", "boolean": "BOOLEAN"}
AGGS = {"count": "count({f})", "count_distinct": "count(DISTINCT {f})", "sum": "sum({f})", "avg": "avg({f})", "min": "min({f})",
        "max": "max({f})", "median": "median({f})", "stddev": "stddev_samp({f})", "first": "first({f})", "last": "last({f})",
        "list": "string_agg(CAST({f} AS VARCHAR), ', ')"}
OPS = {"eq": "=", "ne": "<>", "lt": "<", "le": "<=", "gt": ">", "ge": ">="}
IN, OUT = [Port("in", "Table")], [Port("out", "Table")]


def lit(v: Any) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, (int, float)):
        return repr(v)
    return quote_str(str(v))


def _catalog():
    from services.data.api import get_catalog
    return get_catalog()


def _expr(ctx: Ctx, art: Artifact, expr: str) -> str:
    try:
        return compile_expr(expr, set(ctx.columns(art)))
    except ExprError as e:
        raise NodeError(f"formula: {e}") from e


def _where(ctx: Ctx, art: Artifact, p: dict) -> str:
    parts = []
    for c in p.get("conditions") or []:
        f, op, v = c.get("field"), c.get("op", "eq"), c.get("value")
        ctx.require_columns(art, f)
        col = qi(f)
        if op in OPS:
            parts.append(f"{col} {OPS[op]} {lit(v)}")
        elif op == "contains":
            parts.append(f"contains(lower(CAST({col} AS VARCHAR)), lower({lit(str(v))}))")
        elif op in ("in", "not_in"):
            vals = v if isinstance(v, list) else [x.strip() for x in str(v or "").split(",") if x.strip()]
            parts.append(f"{col} {'NOT ' if op == 'not_in' else ''}IN ({', '.join(lit(x) for x in vals) or 'NULL'})")
        elif op == "is_null":
            parts.append(f"{col} IS NULL")
        elif op == "not_null":
            parts.append(f"{col} IS NOT NULL")
        else:
            raise NodeError(f"unknown condition '{op}'")
    if (p.get("expression") or "").strip():
        parts.append(_expr(ctx, art, p["expression"]))
    if not parts:
        raise NodeError("add at least one condition or a formula")
    return (" OR " if p.get("match") == "any" else " AND ").join(f"({x})" for x in parts)


# ─── sources and sinks ────────────────────────────────────────────────────────

@node("dataset_source", "Dataset", "Input / output", "A dataset from the Data page.", icon="🗄",
      inputs=[], outputs=OUT, params=[Param("dataset", "Dataset", "dataset", required=True)])
def dataset_source(ctx: Ctx, inputs, p):
    info = _catalog().get(p.get("dataset") or "")
    if not info:
        raise NodeError("choose a dataset")
    return {"out": ctx.describe(_catalog().parquet_path(info.id))}


@node("url_source", "File from URL", "Input / output", "Download a CSV, Excel, Parquet, JSON or GeoJSON file.", icon="🔗",
      inputs=[], outputs=OUT, params=[Param("url", "URL", required=True)])
def url_source(ctx: Ctx, inputs, p):
    url = (p.get("url") or "").strip()
    if not url:
        raise NodeError("enter a URL")
    tmp = ctx.out_dir / "download"
    tmp.mkdir(exist_ok=True)
    try:
        path, fmt = ingest.download(url, tmp)
        out = ctx.new_path()
        ingest.file_to_parquet(path, fmt, out)
    except ingest.IngestError as e:
        raise NodeError(str(e)) from e
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return {"out": ctx.describe(out)}


@node("save_dataset", "Save as dataset", "Input / output", "Store the table on the Data page (replaces an earlier save with the same name).",
      icon="💾", inputs=IN, outputs=OUT, params=[Param("name", "Dataset name", required=True), Param("description", "Description", "text")])
def save_dataset(ctx: Ctx, inputs, p):
    name = (p.get("name") or "").strip()
    if not name:
        raise NodeError("enter a dataset name")
    cat = _catalog()
    existing = next((d for d in cat.list(kind="derived") if d.name == name), None)
    ds_id = existing.id if existing else new_id()
    cat.dir_for(ds_id).mkdir(parents=True, exist_ok=True)
    shutil.copy2(inputs["in"].path, cat.parquet_path(ds_id))
    ingest.finalize(cat, ds_id, name=name, kind="derived", fmt="derived", description=p.get("description") or "Saved from a canvas pipeline",
                    source=DatasetSource(kind="derived", query_spec={"pipeline_node": ctx.node_id}),
                    created_at=existing.created_at if existing else None)
    ctx.log(f"{'replaced' if existing else 'created'} dataset {name!r} ({ds_id})")
    return {"out": inputs["in"]}


EXPORT_EXT = {"csv": ".csv", "xlsx": ".xlsx", "parquet": ".parquet", "json": ".json"}


@node("export_file", "Export file", "Input / output",
      "Write the table to a file: it is kept with the run (download it from the node) and, with a path, also saved there.",
      icon="📤", inputs=IN, outputs=[Port("out", "Table"), Port("file", "File", "files", data_type="Document")],
      params=[Param("name", "File name", default="export", help="without extension; the format adds it"),
              Param("format", "Format", "select", "csv", options=["csv", "xlsx", "parquet", "json"]),
              Param("path", "Also save to (optional)",
                    help="a full path on the computer running ARE, e.g. D:\\results\\output.csv; leave empty when using ARE remotely")])
def export_file(ctx: Ctx, inputs, p):
    fmt = p.get("format") or "csv"
    ext = EXPORT_EXT[fmt]
    stem = re.sub(r"[^\w.-]+", "_", str(p.get("name") or "").strip()).strip("._")[:80] or "export"
    folder = ctx.out_dir / "file"
    folder.mkdir(parents=True, exist_ok=True)
    kept = folder / f"{stem}{ext}"
    if fmt == "parquet":
        shutil.copy2(inputs["in"].path, kept)
    elif fmt == "xlsx":
        ctx.df(inputs["in"]).to_excel(kept, index=False, engine="openpyxl")
    else:
        con = ctx.con()
        try:
            opts = "FORMAT csv, HEADER true" if fmt == "csv" else "FORMAT json, ARRAY true"
            con.execute(f"COPY (SELECT * FROM {ctx.source(inputs['in'])}) TO {quote_str(str(kept))} ({opts})")
        finally:
            con.close()
    ctx.log(f"wrote {kept.name} ({kept.stat().st_size:,} bytes); download it from the node")
    raw = str(p.get("path") or "").strip()
    if raw:
        path = Path(raw).expanduser()
        if not path.is_absolute():
            raise NodeError("use a full path, e.g. D:\\results\\output.csv, or leave it empty and download the file")
        if path.suffix.lower() != ext:
            path = path.with_suffix(ext)
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(kept, path)
        ctx.log(f"also saved to {path}")
    return {"out": inputs["in"], "file": ctx.files_artifact(folder, "Document")}


# ─── row and column transforms ────────────────────────────────────────────────

@node("filter_rows", "Filter rows", "Transform", "Keep rows matching conditions and/or a formula.", icon="⏚",
      inputs=IN, outputs=OUT,
      params=[Param("conditions", "Conditions", "conditions", []), Param("match", "Match", "select", "all", options=["all", "any"]),
              Param("expression", "Or a formula", "expression", "", help="e.g. price > 10 and country in ('IN', 'US')")])
def filter_rows(ctx: Ctx, i, p):
    return {"out": ctx.sql_table(f"SELECT * FROM {ctx.source(i['in'])} WHERE {_where(ctx, i['in'], p)}")}


@node("split_rows", "Split rows", "Transform", "Route rows matching a condition to one output and the rest to another.", icon="⑂",
      inputs=IN, outputs=[Port("match", "Matching"), Port("rest", "Not matching")],
      params=[Param("conditions", "Conditions", "conditions", []), Param("match", "Match", "select", "all", options=["all", "any"]),
              Param("expression", "Or a formula", "expression", "")])
def split_rows(ctx: Ctx, i, p):
    cond = _where(ctx, i["in"], p)
    src = ctx.source(i["in"])
    return {"match": ctx.sql_table(f"SELECT * FROM {src} WHERE {cond}"),
            "rest": ctx.sql_table(f"SELECT * FROM {src} WHERE NOT coalesce(({cond}), FALSE)")}


@node("select_columns", "Select columns", "Transform", "Keep (in this order) or drop columns.", icon="☰",
      inputs=IN, outputs=OUT,
      params=[Param("columns", "Columns", "columns", [], required=True), Param("mode", "Mode", "select", "keep", options=["keep", "drop"])])
def select_columns(ctx: Ctx, i, p):
    cols = ctx.require_columns(i["in"], p.get("columns"))
    if not cols:
        raise NodeError("choose at least one column")
    src = ctx.source(i["in"])
    if p.get("mode") == "drop":
        return {"out": ctx.sql_table(f"SELECT * EXCLUDE ({', '.join(map(qi, cols))}) FROM {src}")}
    return {"out": ctx.sql_table(f"SELECT {', '.join(map(qi, cols))} FROM {src}")}


@node("rename_columns", "Rename columns", "Transform", "Give columns new names.", icon="✎",
      inputs=IN, outputs=OUT, params=[Param("mapping", "Old name → new name", "mapping", {})])
def rename_columns(ctx: Ctx, i, p):
    mapping = {k: v for k, v in (p.get("mapping") or {}).items() if str(v).strip()}
    ctx.require_columns(i["in"], list(mapping))
    sel = [f"{qi(c)} AS {qi(str(mapping[c]).strip())}" if c in mapping else qi(c) for c in ctx.columns(i["in"])]
    return {"out": ctx.sql_table(f"SELECT {', '.join(sel)} FROM {ctx.source(i['in'])}")}


@node("cast_types", "Change types", "Transform", "Convert columns to number, integer, text, date, timestamp or boolean (unconvertible values become empty).",
      icon="⇄", inputs=IN, outputs=OUT, params=[Param("mapping", "Column → type", "mapping", {}, options=list(TYPES))])
def cast_types(ctx: Ctx, i, p):
    mapping = p.get("mapping") or {}
    ctx.require_columns(i["in"], list(mapping))
    bad = [t for t in mapping.values() if t not in TYPES]
    if bad:
        raise NodeError(f"unknown type(s): {', '.join(bad)}; use {', '.join(TYPES)}")
    sel = [f"TRY_CAST({qi(c)} AS {TYPES[mapping[c]]}) AS {qi(c)}" if c in mapping else qi(c) for c in ctx.columns(i["in"])]
    return {"out": ctx.sql_table(f"SELECT {', '.join(sel)} FROM {ctx.source(i['in'])}")}


@node("formula_column", "Formula column", "Transform", "Add (or overwrite) a column computed from a formula.", icon="ƒ",
      inputs=IN, outputs=OUT,
      params=[Param("name", "New column", required=True), Param("expression", "Formula", "expression", "", required=True,
                                                                 help="e.g. if(qty > 0, revenue / qty, null)")])
def formula_column(ctx: Ctx, i, p):
    name = (p.get("name") or "").strip()
    if not name:
        raise NodeError("name the new column")
    e = _expr(ctx, i["in"], p.get("expression") or "")
    src = ctx.source(i["in"])
    if name in ctx.columns(i["in"]):
        return {"out": ctx.sql_table(f"SELECT * REPLACE ({e} AS {qi(name)}) FROM {src}")}
    return {"out": ctx.sql_table(f"SELECT *, {e} AS {qi(name)} FROM {src}")}


@node("sort_rows", "Sort", "Transform", "Order rows by one or more columns.", icon="⇅",
      inputs=IN, outputs=OUT,
      params=[Param("columns", "Sort by", "columns", [], required=True), Param("descending", "Descending", "boolean", False)])
def sort_rows(ctx: Ctx, i, p):
    cols = ctx.require_columns(i["in"], p.get("columns"))
    if not cols:
        raise NodeError("choose columns to sort by")
    d = " DESC" if p.get("descending") else " ASC"
    return {"out": ctx.sql_table(f"SELECT * FROM {ctx.source(i['in'])} ORDER BY {', '.join(qi(c) + d + ' NULLS LAST' for c in cols)}")}


@node("limit_rows", "Top / sample rows", "Transform", "Keep the first N rows, or a random sample.", icon="✂",
      inputs=IN, outputs=OUT,
      params=[Param("mode", "Mode", "select", "first", options=["first", "random"]), Param("n", "Rows", "integer", 100),
              Param("seed", "Random seed", "integer", 42)])
def limit_rows(ctx: Ctx, i, p):
    n = int(p.get("n") or 0)
    if n <= 0:
        raise NodeError("rows must be positive")
    src = ctx.source(i["in"])
    if p.get("mode") == "random":
        return {"out": ctx.sql_table(f"SELECT * FROM {src} USING SAMPLE reservoir({n} ROWS) REPEATABLE ({int(p.get('seed') or 0)})")}
    return {"out": ctx.sql_table(f"SELECT * FROM {src} LIMIT {n}")}


@node("deduplicate", "Remove duplicates", "Transform", "Drop repeated rows (all columns, or the chosen key columns).", icon="⧉",
      inputs=IN, outputs=OUT, params=[Param("columns", "Key columns (empty: all)", "columns", [])])
def deduplicate(ctx: Ctx, i, p):
    cols = ctx.require_columns(i["in"], p.get("columns"))
    src = ctx.source(i["in"])
    if not cols:
        return {"out": ctx.sql_table(f"SELECT DISTINCT * FROM {src}")}
    return {"out": ctx.sql_table(f"SELECT DISTINCT ON ({', '.join(map(qi, cols))}) * FROM {src}")}


@node("fill_missing", "Handle missing values", "Transform", "Fill empty cells (value, mean, median, most frequent, zero) or drop rows that have them.",
      icon="▤", inputs=IN, outputs=OUT,
      params=[Param("columns", "Columns (empty: all)", "columns", []),
              Param("strategy", "Strategy", "select", "value", options=["value", "mean", "median", "mode", "zero", "drop_rows"]),
              Param("value", "Fill value", "string", "")])
def fill_missing(ctx: Ctx, i, p):
    cols = ctx.require_columns(i["in"], p.get("columns")) or ctx.columns(i["in"])
    src = ctx.source(i["in"])
    s = p.get("strategy") or "value"
    if s == "drop_rows":
        return {"out": ctx.sql_table(f"SELECT * FROM {src} WHERE {' AND '.join(qi(c) + ' IS NOT NULL' for c in cols)}")}
    types = {c["name"]: c["type"] for c in i["in"].columns}
    repl = []
    for c in cols:
        if s == "value":
            fill = f"TRY_CAST({lit(p.get('value'))} AS {types[c]})"
        elif s == "zero":
            fill = "0"
        elif s == "mode":
            fill = f"(SELECT mode({qi(c)}) FROM {src})"
        else:
            fill = f"(SELECT {s}({qi(c)}) FROM {src})"
        repl.append(f"coalesce({qi(c)}, {fill}) AS {qi(c)}")
    return {"out": ctx.sql_table(f"SELECT * REPLACE ({', '.join(repl)}) FROM {src}")}


@node("aggregate", "Group & aggregate", "Transform", "One row per group with sums, averages, counts…", icon="Σ",
      inputs=IN, outputs=OUT,
      params=[Param("group_by", "Group by", "columns", []),
              Param("aggregations", "Aggregations", "aggregations", [{"fn": "count", "field": None, "alias": "rows"}])])
def aggregate(ctx: Ctx, i, p):
    groups = ctx.require_columns(i["in"], p.get("group_by"))
    sel = list(map(qi, groups))
    aggs = p.get("aggregations") or []
    if not aggs:
        raise NodeError("add at least one aggregation")
    for a in aggs:
        fn, f = a.get("fn", "count"), a.get("field")
        if fn not in AGGS:
            raise NodeError(f"unknown aggregation '{fn}'")
        if f:
            ctx.require_columns(i["in"], f)
        elif fn != "count":
            raise NodeError(f"{fn} needs a column")
        alias = a.get("alias") or (f"{fn}_{f}" if f else "count")
        sel.append(f"{AGGS[fn].format(f=qi(f) if f else '*')} AS {qi(alias)}")
    group = f" GROUP BY {', '.join(map(qi, groups))}" if groups else ""
    order = f" ORDER BY {', '.join(map(qi, groups))}" if groups else ""
    return {"out": ctx.sql_table(f"SELECT {', '.join(sel)} FROM {ctx.source(i['in'])}{group}{order}")}


@node("pivot", "Pivot", "Transform", "Turn the values of one column into columns.", icon="⊞",
      inputs=IN, outputs=OUT,
      params=[Param("index", "Rows (keep)", "columns", []), Param("column", "Column to spread", "column", required=True),
              Param("value", "Values", "column", required=True), Param("fn", "Aggregation", "select", "sum", options=list(AGGS))])
def pivot(ctx: Ctx, i, p):
    idx = ctx.require_columns(i["in"], p.get("index"))
    col, val = ctx.require_columns(i["in"], [p.get("column"), p.get("value")])
    fn = p.get("fn") or "sum"
    if fn not in AGGS:
        raise NodeError(f"unknown aggregation '{fn}'")
    group = f" GROUP BY {', '.join(map(qi, idx))}" if idx else ""
    sub = f"(SELECT {', '.join(map(qi, [*idx, col, val]))} FROM {ctx.source(i['in'])})"
    return {"out": ctx.sql_table(f"PIVOT {sub} ON {qi(col)} USING {AGGS[fn].format(f=qi(val))}{group}")}


@node("unpivot", "Unpivot", "Transform", "Turn columns into rows (wide → long).", icon="⊟",
      inputs=IN, outputs=OUT,
      params=[Param("columns", "Columns to turn into rows", "columns", [], required=True),
              Param("name_column", "Name column", "string", "variable"), Param("value_column", "Value column", "string", "value")])
def unpivot(ctx: Ctx, i, p):
    cols = ctx.require_columns(i["in"], p.get("columns"))
    if not cols:
        raise NodeError("choose columns to unpivot")
    return {"out": ctx.sql_table(f"UNPIVOT (SELECT * FROM {ctx.source(i['in'])}) ON {', '.join(map(qi, cols))} "
                                 f"INTO NAME {qi(p.get('name_column') or 'variable')} VALUE {qi(p.get('value_column') or 'value')}")}


@node("join", "Join", "Combine", "Match rows of two tables on key columns.", icon="⋈",
      inputs=[Port("left", "Left"), Port("right", "Right")], outputs=OUT,
      params=[Param("how", "Join type", "select", "inner", options=["inner", "left", "right", "full", "semi", "anti"]),
              Param("left_on", "Left keys", "columns", [], required=True, port="left"),
              Param("right_on", "Right keys", "columns", [], required=True, port="right")])
def join(ctx: Ctx, i, p):
    lk = ctx.require_columns(i["left"], p.get("left_on"), "left key")
    rk = ctx.require_columns(i["right"], p.get("right_on"), "right key")
    if not lk or len(lk) != len(rk):
        raise NodeError("choose the same number of left and right keys")
    how = p.get("how") or "inner"
    on = " AND ".join(f"l.{qi(a)} = r.{qi(b)}" for a, b in zip(lk, rk))
    L, R = ctx.source(i["left"]), ctx.source(i["right"])
    if how in ("semi", "anti"):
        return {"out": ctx.sql_table(f"SELECT l.* FROM {L} AS l {how.upper()} JOIN {R} AS r ON {on}")}
    # Keys with the same name on both sides become one column (coalesced when right rows may be unmatched on the left)
    shared = {a for a, b in zip(lk, rk) if a == b}
    left_cols = ctx.columns(i["left"])
    lsel = [f"coalesce(l.{qi(c)}, r.{qi(c)}) AS {qi(c)}" if c in shared and how in ("right", "full") else f"l.{qi(c)}" for c in left_cols]
    rsel = [f"r.{qi(c)} AS {qi(c + '_right' if c in left_cols else c)}" for c in ctx.columns(i["right"]) if c not in shared]
    return {"out": ctx.sql_table(f"SELECT {', '.join(lsel + rsel)} FROM {L} AS l {how.upper()} JOIN {R} AS r ON {on}")}


@node("union", "Append tables", "Combine", "Stack the rows of two or three tables, matching columns by name.", icon="⊕",
      inputs=[Port("a", "Table A"), Port("b", "Table B"), Port("c", "Table C", optional=True)], outputs=OUT,
      params=[Param("distinct", "Remove duplicates", "boolean", False)])
def union(ctx: Ctx, i, p):
    parts = [f"SELECT * FROM {ctx.source(i[k])}" for k in ("a", "b", "c") if k in i]
    op = " UNION BY NAME " if p.get("distinct") else " UNION ALL BY NAME "
    return {"out": ctx.sql_table(op.join(parts))}


_SQL_FORBIDDEN = re.compile(r"\b(attach|copy|export|import|install|load|pragma|set|call|read_\w+|glob|httpfs)\b", re.I)


@node("sql_query", "SQL query", "Transform", "Write SQL against the inputs, named input and input2 (DuckDB dialect, no file access).", icon="⌨",
      inputs=[Port("in", "input"), Port("in2", "input2", optional=True)], outputs=OUT,
      params=[Param("sql", "SQL", "code", "SELECT * FROM input", required=True)])
def sql_query(ctx: Ctx, i, p):
    query = (p.get("sql") or "").strip().rstrip(";")
    if not re.match(r"^\s*(select|with|from)\b", query, re.I):
        raise NodeError("the query must start with SELECT, WITH or FROM")
    if ";" in query or _SQL_FORBIDDEN.search(query):
        raise NodeError("only a single SELECT over input/input2 is allowed (no file, extension or settings commands)")
    con = ctx.con()
    try:
        con.execute(f"CREATE TABLE input AS SELECT * FROM {ctx.source(i['in'])}")
        if "in2" in i:
            con.execute(f"CREATE TABLE input2 AS SELECT * FROM {ctx.source(i['in2'])}")
        con.execute("SET enable_external_access = false")
        try:
            df = con.execute(query).df()
        except Exception as e:
            raise NodeError(str(e).splitlines()[0][:400]) from e
    finally:
        con.close()
    return {"out": ctx.write_df(df)}
