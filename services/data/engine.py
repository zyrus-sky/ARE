"""DuckDB access: one in-memory connection per operation, extension downloads disabled."""

from __future__ import annotations

import base64
import datetime as dt
import decimal
import math
import uuid
from pathlib import Path
from typing import Any

import duckdb

from services.common.are_types import ColumnInfo, ColumnProfile, GeoInfo
from services.data.expr import quote_ident, quote_str

NUMERIC_PREFIXES = ("TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT", "UTINYINT", "USMALLINT", "UINTEGER",
                    "UBIGINT", "FLOAT", "DOUBLE", "DECIMAL", "REAL")
MAX_TOP_VALUE_COLUMNS = 60


def connect() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(":memory:")
    # Never fetch extensions from the internet at query time
    con.execute("SET autoinstall_known_extensions = false")
    con.execute("SET autoload_known_extensions = false")
    return con


def parquet_source(path: Path) -> str:
    return f"read_parquet({quote_str(str(path))})"


def is_numeric(type_name: str) -> bool:
    return type_name.upper().startswith(NUMERIC_PREFIXES)


def columns_of(con: duckdb.DuckDBPyConnection, source_sql: str) -> list[ColumnInfo]:
    rows = con.execute(f"DESCRIBE SELECT * FROM {source_sql}").fetchall()
    return [ColumnInfo(name=r[0], type=str(r[1]), role="measure" if is_numeric(str(r[1])) else "dimension")
            for r in rows]


def json_value(v: Any) -> Any:
    if v is None or isinstance(v, (bool, int, str)):
        return v
    if isinstance(v, float):
        return None if math.isnan(v) or math.isinf(v) else v
    if isinstance(v, decimal.Decimal):
        return float(v)
    if isinstance(v, (dt.datetime, dt.date, dt.time)):
        return v.isoformat()
    if isinstance(v, dt.timedelta):
        return v.total_seconds()
    if isinstance(v, uuid.UUID):
        return str(v)
    if isinstance(v, (bytes, bytearray, memoryview)):
        return base64.b64encode(bytes(v)).decode()
    if isinstance(v, (list, tuple)):
        return [json_value(x) for x in v]
    if isinstance(v, dict):
        return {str(k): json_value(x) for k, x in v.items()}
    return str(v)


def fetch_rows(con: duckdb.DuckDBPyConnection, sql: str, params: list | None = None) -> tuple[list[ColumnInfo], list[dict]]:
    cur = con.execute(sql, params or [])
    desc = cur.description or []
    names = [d[0] for d in desc]
    types = [str(d[1]) for d in desc]
    rows = [{n: json_value(v) for n, v in zip(names, r)} for r in cur.fetchall()]
    return [ColumnInfo(name=n, type=t, role="measure" if is_numeric(t) else "dimension") for n, t in zip(names, types)], rows


def profile(con: duckdb.DuckDBPyConnection, source_sql: str, columns: list[ColumnInfo], row_count: int) -> list[ColumnProfile]:
    """Per-column statistics via SUMMARIZE, plus the most frequent values of text columns."""
    stats = {r[0]: r for r in con.execute(f"SUMMARIZE SELECT * FROM {source_sql}").fetchall()}
    # SUMMARIZE columns: name, type, min, max, approx_unique, avg, std, q25, q50, q75, count, null_percentage
    out: list[ColumnProfile] = []
    text_cols = 0
    for c in columns:
        s = stats.get(c.name)
        p = ColumnProfile(name=c.name, type=c.type, count=row_count)
        if s:
            null_pct = float(s[11] or 0)
            p.nulls = round(row_count * null_pct / 100)
            p.distinct = int(s[4]) if s[4] is not None else None
            p.min, p.max = json_value(s[2]), json_value(s[3])
            if is_numeric(c.type):
                p.min, p.max = _typed(s[2], c.type), _typed(s[3], c.type)
                p.mean = _num(s[5])
                p.std = _num(s[6])
                p.q25, p.q50, p.q75 = (json_value(_num(x)) for x in (s[7], s[8], s[9]))
        if not is_numeric(c.type) and text_cols < MAX_TOP_VALUE_COLUMNS and (p.distinct or 0) <= 100_000:
            text_cols += 1
            col = quote_ident(c.name)
            top = con.execute(f"SELECT {col}, count(*) AS n FROM {source_sql} WHERE {col} IS NOT NULL "
                              f"GROUP BY 1 ORDER BY 2 DESC LIMIT 5").fetchall()
            p.top = [(json_value(v), int(n)) for v, n in top]
        out.append(p)
    return out


def _typed(v: Any, type_name: str) -> float | int | None:
    """SUMMARIZE reports min/max as text; give numeric columns their numbers back."""
    f = _num(v)
    if f is not None and "INT" in type_name.upper() and f.is_integer():
        return int(f)
    return f


def _num(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) or math.isinf(f) else f


_LAT_NAMES = ("lat", "latitude", "lat_deg", "y_lat", "decimallatitude")
_LON_NAMES = ("lon", "lng", "long", "longitude", "lon_deg", "x_lon", "decimallongitude")


def detect_geo(columns: list[ColumnInfo], prof: list[ColumnProfile] | None, geometry: str | None = None) -> GeoInfo | None:
    """Latitude/longitude columns by name, confirmed by value ranges when a profile is available."""
    numeric = {c.name.lower(): c.name for c in columns if is_numeric(c.type)}
    lat = next((numeric[n] for n in _LAT_NAMES if n in numeric), None)
    lon = next((numeric[n] for n in _LON_NAMES if n in numeric), None)
    if not (lat and lon):
        return None
    ranges = {p.name: (p.min, p.max) for p in prof or []}
    for col, limit in ((lat, 90), (lon, 180)):
        lo, hi = ranges.get(col, (None, None))
        if lo is not None and hi is not None and (float(lo) < -limit or float(hi) > limit):
            return None
    return GeoInfo(lat=lat, lon=lon, geometry=geometry)
