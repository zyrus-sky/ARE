"""Dataset catalog and query types (F1). Mirrored in packages/types/src/dataset.ts."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

DatasetKind = Literal["upload", "file", "url", "database", "derived", "sample"]
FilterOp = Literal["eq", "ne", "lt", "le", "gt", "ge", "in", "not_in", "contains", "starts_with",
                   "between", "is_null", "not_null"]
AggFn = Literal["count", "count_distinct", "sum", "avg", "min", "max", "median", "stddev", "var", "p25", "p75"]
DatePart = Literal["year", "quarter", "month", "week", "day", "hour"]


class ColumnInfo(BaseModel):
    name: str
    type: str                      # DuckDB type name, e.g. BIGINT, DOUBLE, VARCHAR, DATE, TIMESTAMP
    role: Literal["dimension", "measure"] = "dimension"


class ColumnProfile(BaseModel):
    name: str
    type: str
    count: int = 0
    nulls: int = 0
    distinct: int | None = None    # approximate
    min: Any = None
    max: Any = None
    mean: float | None = None
    std: float | None = None
    q25: Any = None
    q50: Any = None
    q75: Any = None
    top: list[tuple[Any, int]] = Field(default_factory=list)  # most frequent values (text columns)


class GeoInfo(BaseModel):
    lat: str
    lon: str
    geometry: str | None = None    # column holding GeoJSON geometry, for GeoJSON imports


class DatasetSource(BaseModel):
    kind: DatasetKind
    path: str | None = None        # original local file (file/upload) — remembered for refresh
    url: str | None = None
    database: str | None = None    # database file path or connection URL without password
    table: str | None = None
    sheet: str | None = None
    query_spec: dict[str, Any] | None = None  # derived datasets


class DatasetInfo(BaseModel):
    id: str
    name: str
    description: str = ""
    kind: DatasetKind
    format: str                    # csv, tsv, xlsx, parquet, json, jsonl, geojson, sqlite, duckdb, sql, derived
    source: DatasetSource
    columns: list[ColumnInfo] = Field(default_factory=list)
    row_count: int = 0
    size_bytes: int = 0
    tags: list[str] = Field(default_factory=list)
    geo: GeoInfo | None = None
    profile: list[ColumnProfile] | None = None
    created_at: str
    updated_at: str


class CalculatedField(BaseModel):
    name: str
    expr: str


class Filter(BaseModel):
    field: str
    op: FilterOp
    value: Any = None


class GroupBy(BaseModel):
    field: str
    date_part: DatePart | None = None
    bin: float | None = None       # numeric bin width
    alias: str | None = None


class Aggregate(BaseModel):
    fn: AggFn
    field: str | None = None       # None only for count(*)
    alias: str | None = None


class OrderBy(BaseModel):
    field: str
    desc: bool = False


class QuerySpec(BaseModel):
    dataset_id: str
    select: list[str] = Field(default_factory=list)          # plain columns (ignored when grouping)
    calculated: list[CalculatedField] = Field(default_factory=list)
    filters: list[Filter] = Field(default_factory=list)
    group_by: list[GroupBy] = Field(default_factory=list)
    aggregates: list[Aggregate] = Field(default_factory=list)
    order_by: list[OrderBy] = Field(default_factory=list)
    limit: int = 1000
    offset: int = 0
    count_total: bool = False


class QueryResult(BaseModel):
    columns: list[ColumnInfo]
    rows: list[dict[str, Any]]
    total: int | None = None       # rows matching the query, when count_total was requested
    truncated: bool = False
    sql: str                       # the compiled SQL, shown for transparency and exportable
    elapsed_ms: float


# ─── F2: sheets (visual queries) and dashboards ──────────────────────────────

Mark = Literal["auto", "bar", "line", "area", "scatter", "pie", "table", "kpi", "map", "histogram", "box", "heatmap"]


class ShelfField(BaseModel):
    field: str
    agg: AggFn | Literal["none"] | None = None   # None: dimension; "none": a measure shown row by row
    date_part: DatePart | None = None
    bin: float | None = None


class SheetSpec(BaseModel):
    id: str = ""
    name: str = "Sheet"
    dataset_id: str
    columns: list[ShelfField] = Field(default_factory=list)   # x axis
    rows: list[ShelfField] = Field(default_factory=list)      # y axis
    color: ShelfField | None = None
    size: ShelfField | None = None
    label: ShelfField | None = None
    detail: list[ShelfField] = Field(default_factory=list)
    filters: list[Filter] = Field(default_factory=list)
    calculated: list[CalculatedField] = Field(default_factory=list)
    mark: Mark = "auto"
    sort: OrderBy | None = None
    limit: int = 5000
    palette: str | None = None
    created_at: str = ""
    updated_at: str = ""


class Encoding(BaseModel):
    """How the rendered result maps to the chart: names of result columns."""
    x: list[str] = Field(default_factory=list)
    y: list[str] = Field(default_factory=list)
    color: str | None = None
    size: str | None = None
    label: str | None = None
    lat: str | None = None
    lon: str | None = None


class SheetResult(BaseModel):
    mark: Mark                     # resolved (never "auto")
    encoding: Encoding
    result: QueryResult
    notes: list[str] = Field(default_factory=list)


class DashboardWidget(BaseModel):
    id: str
    kind: Literal["sheet", "text"] = "sheet"
    sheet_id: str | None = None
    title: str | None = None
    text: str | None = None        # markdown for text widgets
    x: int = 0                     # 12-column grid
    y: int = 0
    w: int = 6
    h: int = 4


class DashboardSpec(BaseModel):
    id: str = ""
    name: str = "Dashboard"
    description: str = ""
    widgets: list[DashboardWidget] = Field(default_factory=list)
    filters: list[Filter] = Field(default_factory=list)  # applied to every widget whose dataset has the field
    created_at: str = ""
    updated_at: str = ""
