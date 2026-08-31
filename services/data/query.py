"""Structured queries (QuerySpec) → DuckDB SQL over a dataset's Parquet file.

The UI never sends SQL: it sends fields, filters, groupings and aggregates. Field names are checked against the
dataset schema, values are bound as parameters, and calculated fields go through ``expr.compile_expr``.
"""

from __future__ import annotations

import time
from pathlib import Path

from services.common.are_types import ColumnInfo, DatasetInfo, QueryResult, QuerySpec
from services.data import engine
from services.data.expr import ExprError, compile_expr, quote_ident, quote_str

MAX_LIMIT = 100_000
_AGG_SQL = {
    "count": "count({f})", "count_distinct": "count(DISTINCT {f})", "sum": "sum({f})", "avg": "avg({f})",
    "min": "min({f})", "max": "max({f})", "median": "median({f})", "stddev": "stddev_samp({f})",
    "var": "var_samp({f})", "p25": "quantile_cont({f}, 0.25)", "p75": "quantile_cont({f}, 0.75)",
}


class QueryError(ValueError):
    pass


def compile_query(spec: QuerySpec, info: DatasetInfo, parquet: Path) -> tuple[str, list, str]:
    """Returns (sql without LIMIT/OFFSET, params, count_sql)."""
    ordered = [c.name for c in info.columns]  # output order when no columns are chosen
    known = set(ordered)
    ctes = [f"base AS (SELECT * FROM {engine.parquet_source(parquet)})"]
    prev = "base"
    for i, calc in enumerate(spec.calculated):
        name = calc.name.strip()
        if not name:
            raise QueryError("calculated field needs a name")
        try:
            sql_expr = compile_expr(calc.expr, known)
        except ExprError as e:
            raise QueryError(f"calculated field '{name}': {e}") from e
        ctes.append(f"calc{i} AS (SELECT *, {sql_expr} AS {quote_ident(name)} FROM {prev})")
        known.add(name)
        ordered.append(name)
        prev = f"calc{i}"

    def field(name: str) -> str:
        if name not in known:
            raise QueryError(f"unknown field '{name}'")
        return quote_ident(name)

    where, params = [], []
    for f in spec.filters:
        col, op, v = field(f.field), f.op, f.value
        if op in ("is_null", "not_null"):
            where.append(f"{col} IS {'NOT ' if op == 'not_null' else ''}NULL")
        elif op in ("in", "not_in"):
            vals = v if isinstance(v, list) else [v]
            if not vals:
                where.append("FALSE" if op == "in" else "TRUE")
                continue
            where.append(f"{col} {'NOT IN' if op == 'not_in' else 'IN'} ({', '.join('?' for _ in vals)})")
            params += vals
        elif op == "between":
            if not (isinstance(v, list) and len(v) == 2):
                raise QueryError("'between' needs [low, high]")
            where.append(f"{col} BETWEEN ? AND ?")
            params += v
        elif op == "contains":
            where.append(f"contains(lower(CAST({col} AS VARCHAR)), lower(?))")
            params.append(str(v))
        elif op == "starts_with":
            where.append(f"starts_with(lower(CAST({col} AS VARCHAR)), lower(?))")
            params.append(str(v))
        else:
            sym = {"eq": "=", "ne": "<>", "lt": "<", "le": "<=", "gt": ">", "ge": ">="}[op]
            where.append(f"{col} {sym} ?")
            params.append(v)

    select, group_exprs, out_names = [], [], []
    if spec.group_by or spec.aggregates:
        for g in spec.group_by:
            col = field(g.field)
            if g.date_part:
                expr = f"date_trunc('{g.date_part}', CAST({col} AS TIMESTAMP))"
            elif g.bin:
                if g.bin <= 0:
                    raise QueryError("bin width must be positive")
                expr = f"floor({col} / {float(g.bin)!r}) * {float(g.bin)!r}"
            else:
                expr = col
            alias = g.alias or g.field
            select.append(f"{expr} AS {quote_ident(alias)}")
            group_exprs.append(expr)
            out_names.append(alias)
        for a in spec.aggregates:
            if a.field is None and a.fn != "count":
                raise QueryError(f"{a.fn} needs a field")
            f = "*" if a.field is None else field(a.field)
            alias = a.alias or (f"{a.fn}_{a.field}" if a.field else "count")
            select.append(f"{_AGG_SQL[a.fn].format(f=f)} AS {quote_ident(alias)}")
            out_names.append(alias)
    else:
        cols = spec.select or ordered
        select = [field(c) for c in cols]
        out_names = list(cols)
    for o in spec.order_by:
        if o.field not in out_names and o.field not in known:
            raise QueryError(f"cannot sort by '{o.field}'")

    body = f"SELECT {', '.join(select)} FROM {prev}"
    if where:
        body += " WHERE " + " AND ".join(where)
    if group_exprs:
        body += " GROUP BY " + ", ".join(group_exprs)
    order = [f"{quote_ident(o.field)} {'DESC' if o.desc else 'ASC'} NULLS LAST" for o in spec.order_by]
    if not order and group_exprs:
        order = [f"{quote_ident(n)} ASC NULLS LAST" for n in out_names[: len(group_exprs)]]
    with_sql = "WITH " + ", ".join(ctes) + " "
    count_sql = f"{with_sql}SELECT count(*) FROM ({body}) AS q"
    sql = f"{with_sql}{body}" + (f" ORDER BY {', '.join(order)}" if order else "")
    return sql, params, count_sql


def run_query(spec: QuerySpec, info: DatasetInfo, parquet: Path) -> QueryResult:
    base_sql, params, count_sql = compile_query(spec, info, parquet)
    limit = max(0, min(spec.limit, MAX_LIMIT))
    sql = f"{base_sql} LIMIT {limit + 1} OFFSET {max(0, spec.offset)}"
    t0 = time.perf_counter()
    con = engine.connect()
    try:
        try:
            columns, rows = engine.fetch_rows(con, sql, params)
            total = con.execute(count_sql, params).fetchone()[0] if spec.count_total else None
        except Exception as e:  # DuckDB conversion / type errors are user errors here
            raise QueryError(str(e).split("\n")[0][:300]) from e
    finally:
        con.close()
    truncated = len(rows) > limit
    shown_sql = f"{base_sql} LIMIT {limit}" + (f" OFFSET {spec.offset}" if spec.offset else "")
    return QueryResult(columns=columns, rows=rows[:limit], total=total, truncated=truncated, sql=shown_sql,
                       elapsed_ms=round((time.perf_counter() - t0) * 1000, 1))


def preview(info: DatasetInfo, parquet: Path, limit: int = 100, offset: int = 0) -> QueryResult:
    return run_query(QuerySpec(dataset_id=info.id, limit=limit, offset=offset, count_total=False), info, parquet)


def check_expr(expr: str, info: DatasetInfo, parquet: Path, earlier: list | None = None) -> ColumnInfo:
    """Validate a calculated field against the dataset and report the type DuckDB gives it."""
    from services.common.are_types import CalculatedField
    probe = QuerySpec(dataset_id=info.id, calculated=[*(earlier or []), CalculatedField(name="__probe__", expr=expr)],
                      select=["__probe__"], limit=1)
    result = run_query(probe, info, parquet)
    return ColumnInfo(name="__probe__", type=result.columns[0].type,
                      role="measure" if engine.is_numeric(result.columns[0].type) else "dimension")


def materialize(spec: QuerySpec, info: DatasetInfo, parquet: Path, out: Path) -> None:
    """Write the full result of ``spec`` (no row limit) to a Parquet file."""
    sql, params, _ = compile_query(spec, info, parquet)
    con = engine.connect()
    try:
        try:
            con.execute(f"COPY ({sql}) TO {quote_str(str(out))} (FORMAT parquet, COMPRESSION zstd)", params)
        except Exception as e:
            raise QueryError(str(e).splitlines()[0][:300]) from e
    finally:
        con.close()
