// Dataset catalog and query types (F1). Python source of truth: services/common/are_types/dataset.py

export type DatasetKind = 'upload' | 'file' | 'url' | 'database' | 'derived' | 'sample';
export type FilterOp = 'eq' | 'ne' | 'lt' | 'le' | 'gt' | 'ge' | 'in' | 'not_in' | 'contains' | 'starts_with'
  | 'between' | 'is_null' | 'not_null';
export type AggFn = 'count' | 'count_distinct' | 'sum' | 'avg' | 'min' | 'max' | 'median' | 'stddev' | 'var' | 'p25' | 'p75';
export type DatePart = 'year' | 'quarter' | 'month' | 'week' | 'day' | 'hour';

export interface ColumnInfo {
  name: string;
  /** DuckDB type name, e.g. BIGINT, DOUBLE, VARCHAR, DATE, TIMESTAMP */
  type: string;
  role: 'dimension' | 'measure';
}

export interface ColumnProfile {
  name: string;
  type: string;
  count: number;
  nulls: number;
  distinct?: number | null;
  min?: unknown;
  max?: unknown;
  mean?: number | null;
  std?: number | null;
  q25?: unknown;
  q50?: unknown;
  q75?: unknown;
  /** most frequent values of text columns: [value, count] */
  top: [unknown, number][];
}

export interface GeoInfo { lat: string; lon: string; geometry?: string | null }

export interface DatasetSource {
  kind: DatasetKind;
  path?: string | null;
  url?: string | null;
  database?: string | null;
  table?: string | null;
  sheet?: string | null;
  query_spec?: Record<string, unknown> | null;
}

export interface DatasetInfo {
  id: string;
  name: string;
  description: string;
  kind: DatasetKind;
  format: string;
  source: DatasetSource;
  columns: ColumnInfo[];
  row_count: number;
  size_bytes: number;
  tags: string[];
  geo?: GeoInfo | null;
  profile?: ColumnProfile[] | null;
  created_at: string;
  updated_at: string;
}

export interface CalculatedField { name: string; expr: string }
export interface QueryFilter { field: string; op: FilterOp; value?: unknown }
export interface GroupBy { field: string; date_part?: DatePart | null; bin?: number | null; alias?: string | null }
export interface Aggregate { fn: AggFn; field?: string | null; alias?: string | null }
export interface OrderBy { field: string; desc?: boolean }

export interface QuerySpec {
  dataset_id: string;
  select?: string[];
  calculated?: CalculatedField[];
  filters?: QueryFilter[];
  group_by?: GroupBy[];
  aggregates?: Aggregate[];
  order_by?: OrderBy[];
  limit?: number;
  offset?: number;
  count_total?: boolean;
}

export interface QueryResult {
  columns: ColumnInfo[];
  rows: Record<string, unknown>[];
  total?: number | null;
  truncated: boolean;
  /** the compiled SQL, for transparency and export */
  sql: string;
  elapsed_ms: number;
}

export interface ImportResult { datasets: DatasetInfo[]; errors: string[] }

// ─── F2: sheets (visual queries) and dashboards ─────────────────────────────

export type Mark = 'auto' | 'bar' | 'line' | 'area' | 'scatter' | 'pie' | 'table' | 'kpi' | 'map' | 'histogram' | 'box' | 'heatmap';

export interface ShelfField {
  field: string;
  /** null: dimension; 'none': a measure shown row by row */
  agg?: AggFn | 'none' | null;
  date_part?: DatePart | null;
  bin?: number | null;
}

export interface SheetSpec {
  id?: string;
  name: string;
  dataset_id: string;
  columns: ShelfField[];
  rows: ShelfField[];
  color?: ShelfField | null;
  size?: ShelfField | null;
  label?: ShelfField | null;
  detail?: ShelfField[];
  filters: QueryFilter[];
  calculated: CalculatedField[];
  mark: Mark;
  sort?: OrderBy | null;
  limit?: number;
  palette?: string | null;
  created_at?: string;
  updated_at?: string;
}

export interface Encoding {
  x: string[];
  y: string[];
  color?: string | null;
  size?: string | null;
  label?: string | null;
  lat?: string | null;
  lon?: string | null;
}

export interface SheetResult {
  mark: Exclude<Mark, 'auto'>;
  encoding: Encoding;
  result: QueryResult;
  notes: string[];
}

export interface DashboardWidget {
  id: string;
  kind: 'sheet' | 'text';
  sheet_id?: string | null;
  title?: string | null;
  text?: string | null;
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface DashboardSpec {
  id?: string;
  name: string;
  description?: string;
  widgets: DashboardWidget[];
  filters: QueryFilter[];
  created_at?: string;
  updated_at?: string;
}
